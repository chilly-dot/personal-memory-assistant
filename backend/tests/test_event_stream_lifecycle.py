"""Even cancellation during the first SSE message must release its subscriber."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from backend.api import events as endpoint
from backend.events.bus import EventBus


class EventStreamLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_unstarted_and_normally_closed_streams_do_not_leak(self):
        bus=EventBus()
        with patch.object(endpoint,'bus',bus):
            response=await endpoint.events(SimpleNamespace(cookies={}))
            self.assertEqual(len(bus._subscribers),0)
            await response.body_iterator.aclose()
            self.assertEqual(len(bus._subscribers),0)
            response=await endpoint.events(SimpleNamespace(cookies={}))
            self.assertIn('SSE connected',await response.body_iterator.__anext__())
            self.assertEqual(len(bus._subscribers),1)
            await response.body_iterator.aclose()
            self.assertEqual(len(bus._subscribers),0)

    async def test_cancellation_before_first_hello_releases_subscription(self):
        bus=EventBus();started=asyncio.Event();blocked=asyncio.Event()
        async def slow_publish(event):
            started.set();await blocked.wait()
        with patch.object(endpoint,'bus',bus),patch.object(bus,'publish',slow_publish):
            response=await endpoint.events(SimpleNamespace(cookies={}))
            task=asyncio.create_task(response.body_iterator.__anext__())
            await asyncio.wait_for(started.wait(),timeout=1)
            self.assertEqual(len(bus._subscribers),1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
            self.assertEqual(len(bus._subscribers),0)
