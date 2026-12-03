"""Manual Bell policy regressions; no API, database or queue is used."""
import json
import threading
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
from engineering.controllers import bell_manual as manual


class Cache:
    def __init__(self):
        self.values = {}
        self.now = 1000
        self.mutex = threading.RLock()

    def time(self):
        return self.now, 0

    def make_key(self, value):
        return 'test-site|' + value

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, **kwargs):
        self.values[key] = value

    def lock(self, *args, **kwargs):
        return self.mutex


class ManualCooldownTests(unittest.TestCase):
    def setUp(self):
        self.cache = Cache()
        self.jobs = {}
        self.patches = [patch.object(frappe, 'cache', self.cache),
            patch.object(frappe, 'local', SimpleNamespace()),
            patch.object(frappe, 'has_permission'),
            patch.object(manual, '_external_busy', return_value=False),
            patch.object(manual, '_execution_locks', side_effect=lambda: nullcontext()),
            patch.object(manual, 'get_job_status', side_effect=lambda job: self.jobs.get(job)),
            patch.object(manual, 'fleet_retry_at', return_value=None)]
        for item in self.patches:
            item.start();self.addCleanup(item.stop)

    def test_double_click_and_switch_buttons_share_300_seconds(self):
        calls = []
        first = manual.manual_action('Test Connection')(lambda: calls.append('test') or {'ok':True})
        second = manual.manual_action('Fault Codes')(lambda: calls.append('fault') or {'ok':True})
        result = first()
        self.assertEqual(result['manual_state']['retry_after'],300)
        self.assertEqual(second()['status'],'cooldown')
        self.assertEqual(first()['retry_after'],300)
        self.assertEqual(calls,['test'])
        self.cache.now += 299
        self.assertEqual(second()['retry_after'],1)
        self.cache.now += 1
        self.assertTrue(second()['ok'])
        self.assertEqual(calls,['test','fault'])

    def test_refresh_and_other_user_read_same_server_deadline(self):
        token,_ = manual.reserve('Sync Now')
        manual.release(token)
        self.cache.now += 41
        self.assertEqual(manual.button_status()['retry_at'],1300)
        self.assertEqual(manual.button_status()['retry_after'],259)
        with patch.object(frappe,'session',SimpleNamespace(user='another-user')):
            self.assertEqual(manual.reserve('Fuel')[1]['retry_after'],259)

    def test_concurrent_users_get_only_one_reservation(self):
        results=[]
        barrier=threading.Barrier(8)
        def click():
            barrier.wait();results.append(manual.reserve('Fetch Fleet'))
        threads=[threading.Thread(target=click) for _ in range(8)]
        for thread in threads:thread.start()
        for thread in threads:thread.join()
        self.assertEqual(sum(token is not None for token,_ in results),1)

    def test_queued_pull_stays_active_after_300_seconds(self):
        token,_ = manual.reserve('Fuel & Operating Hours',queued=True)
        state=json.loads(next(iter(self.cache.values.values())))
        self.jobs[state['job_id']]='queued'
        self.cache.now+=900
        token2,response=manual.reserve('Fuel')
        self.assertIsNone(token2)
        self.assertEqual(response['status'],'in_progress')
        self.assertEqual(response['retry_after'],0)
        self.jobs[state['job_id']]='finished'
        token2,_=manual.reserve('Fuel')
        self.assertIsNotNone(token2)
        manual.release(token)  # An old worker cannot clear a newer reservation.
        self.assertTrue(manual.button_status()['active'])

    def test_exception_releases_active_but_keeps_cooldown(self):
        @manual.manual_action('Fault Codes')
        def fail():raise RuntimeError('injected')
        with self.assertRaises(RuntimeError):fail()
        status=manual.button_status()
        self.assertFalse(status['active'])
        self.assertEqual(status['retry_after'],300)

    def test_busy_skips_reservation_and_fleet_block_keeps_shared_timer(self):
        callback=Mock(return_value={'ok':True})
        action=manual.manual_action('Sync Now',fleet=True)(callback)
        with patch.object(manual,'_external_busy',return_value=True):
            self.assertEqual(action()['status'],'in_progress')
        with patch.object(manual,'fleet_retry_at',return_value=1100):
            self.assertEqual(action()['retry_after'],300)
        callback.assert_not_called()
        self.assertFalse(manual.button_status()['active'])
        self.assertEqual(manual.button_status()['retry_after'],300)

    def test_reservation_precedes_enqueue_and_rollback_cleans_active(self):
        rollback=Mock()
        with patch.object(frappe,'db',SimpleNamespace(after_rollback=rollback)):
            @manual.manual_action('Combined',queued=True)
            def enqueue():
                reservation=manual.current_reservation()
                self.assertTrue(manual.button_status()['active'])
                self.assertTrue(reservation['job_id'])
                return {'ok':True,'queued':True}
            self.assertTrue(enqueue()['ok'])
        rollback.add.call_args.args[0]()
        self.assertFalse(manual.button_status()['active'])
        self.assertEqual(manual.button_status()['retry_after'],300)

    def test_permission_is_checked_before_reserving(self):
        callback=Mock()
        with patch.object(frappe,'has_permission',side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                manual.manual_action('Sync Now')(callback)()
        self.assertEqual(self.cache.values,{})
        callback.assert_not_called()

    def test_all_six_public_buttons_reject_without_api_queue_or_records(self):
        from engineering.controllers import bell, bell_additional
        token,_=manual.reserve('seed')
        manual.release(token)
        with patch.object(bell,'_run') as sync, patch.object(bell,'BellClient') as client, \
             patch.object(bell_additional,'_run') as extra, patch.object(frappe,'enqueue') as queue:
            for method in (bell.test_connection,bell.fetch_fleet,bell.sync_now,
                    bell.pull_fault_codes,bell.pull_fuel_consumption,bell.pull_fuel_and_operating_hours_now):
                result=method()
                self.assertTrue(result['blocked'])
                self.assertEqual(result['retry_at'],1300)
            sync.assert_not_called();client.assert_not_called()
            extra.assert_not_called();queue.assert_not_called()

    def test_fleet_rejection_is_not_a_result_failure(self):
        from engineering.controllers import bell
        from engineering.controllers.bell_client import BellRequestBlocked
        with patch.object(bell,'_settings'), patch.object(bell,'BellClient') as client, \
             patch.object(bell,'_status') as status, patch.object(frappe,'log_error') as errors:
            client.return_value.fetch_fleet.side_effect=BellRequestBlocked('cooldown',retry_at=1300)
            response=bell._run(True)
            self.assertTrue(response['blocked'])
            status.assert_not_called();errors.assert_not_called()

    def test_fleet_rejection_does_not_create_failed_hours(self):
        from engineering.controllers import bell_operating_hours as hours
        from engineering.controllers.bell_client import BellRequestBlocked
        with patch.object(hours,'_settings',return_value=SimpleNamespace(machine_mappings=[])), \
             patch.object(hours,'BellClient') as client, patch.object(hours,'_record_failed_reading') as failed, \
             patch.object(hours,'_set_retrieval_status') as status:
            client.return_value.fetch_fleet.side_effect=BellRequestBlocked('cooldown',retry_at=1300)
            with self.assertRaises(BellRequestBlocked):hours._pull(manual=True)
            failed.assert_not_called();status.assert_not_called()

    def test_dead_sync_worker_clears_progress_without_resetting_timer(self):
        manual.reserve('Fetch Fleet')
        with patch.object(manual.os,'kill',side_effect=ProcessLookupError):
            state=manual.button_status()
        self.assertFalse(state['active'])
        self.assertEqual(state['retry_after'],300)

    def test_mutex_contention_returns_in_progress_not_exception(self):
        from redis.exceptions import LockError
        with patch.object(manual,'_mutex',side_effect=LockError):
            result=manual.manual_action('Test')(Mock())()
            self.assertEqual(result['status'],'in_progress')
            self.assertEqual(manual.get_button_status()['status'],'in_progress')

    def test_combined_endpoint_queues_once_and_worker_owns_reservation(self):
        from engineering.controllers import bell
        with patch.object(frappe,'db',SimpleNamespace(after_rollback=Mock())), \
             patch.object(bell,'_settings'), patch.object(frappe,'enqueue') as queue, \
             patch.object(frappe,'clear_document_cache'), \
             patch.object(bell,'_run_fuel_and_operating_hours_sync',return_value={'ok':True}) as work:
            result=bell.pull_fuel_and_operating_hours_now()
            self.assertTrue(result['ok'])
            self.assertTrue(result['manual_state']['active'])
            blocked=bell.pull_fuel_and_operating_hours_now()
            self.assertTrue(blocked['blocked'])
            queue.assert_called_once()
            options=queue.call_args.kwargs
            state=json.loads(next(iter(self.cache.values.values())))
            self.assertEqual(options['manual_token'],state['token'])
            self.assertEqual(options['job_id'],state['job_id'])
            bell.run_fuel_and_operating_hours_sync(manual_token=options['manual_token'])
            work.assert_called_once()
            self.assertFalse(manual.button_status()['active'])
            self.assertEqual(manual.button_status()['retry_after'],300)
            bell.run_fuel_and_operating_hours_sync(manual_token=options['manual_token'])
            work.assert_called_once()

    def test_worker_and_cleanup_contention_do_not_raise(self):
        from redis.exceptions import LockError
        token, _ = manual.reserve('Test')
        callback = Mock(return_value={'ok': True})
        with patch.object(manual, '_mutex', side_effect=LockError):
            self.assertEqual(manual.run_reserved(token, callback)['status'], 'in_progress')
        callback.assert_not_called()
        self.cache.now += 300
        token, _ = manual.reserve('Test')
        # Even when cleanup cannot obtain the mutex, preserve the callback result.
        with patch.object(manual, '_mutex', side_effect=lambda: nullcontext()), \
             patch.object(self.cache, 'lock', side_effect=LockError):
            self.assertEqual(manual.run_reserved(token, callback), {'ok': True})
        callback.assert_called_once()

    def test_queued_fuel_worker_owns_its_button_reservation(self):
        from engineering.controllers import bell_fuel
        frappe.local.site='test-site'
        token,_=manual.reserve('Fuel & Operating Hours',queued=True)
        def execute():
            bell_fuel.claim_request()
            return {'ok':True}
        result=manual.run_reserved(token,execute)
        self.assertTrue(result.get('ok'),result)
        self.assertIsNone(manual.current_reservation())
        self.assertEqual(float(self.cache.get(self.cache.make_key(bell_fuel.FUEL_TIMER))),1300)

    def test_original_fleet_reservation_still_rejects_recent_scheduled_request(self):
        from engineering.controllers import bell_client
        from datetime import datetime
        db = Mock()
        db.sql.return_value = [(1,)]
        db.get_single_value.return_value = datetime.now()
        frappe.local.site = 'test-site'
        with patch.object(frappe, 'db', db), \
             patch('frappe.utils.now_datetime', return_value=db.get_single_value.return_value), \
             patch.object(bell_client, 'fleet_retry_at', return_value=1300):
            with self.assertRaises(bell_client.BellRequestBlocked) as caught:
                bell_client._claim_fleet_request()
        self.assertEqual(caught.exception.retry_at, 1300)
        db.set_single_value.assert_not_called()
        db.commit.assert_not_called()
