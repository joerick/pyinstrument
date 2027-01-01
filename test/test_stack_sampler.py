import contextvars
import sys
import time

import pytest

from pyinstrument import stack_sampler

from .util import do_nothing, flaky_in_ci, tidy_up_profiler_state_on_fail


class SampleCounter:
    count = 0

    def sample(self, stack, time, async_state):
        self.count += 1


def test_create():
    sampler = stack_sampler.get_stack_sampler()
    assert sampler is not None

    assert sampler is stack_sampler.get_stack_sampler()


@flaky_in_ci
@tidy_up_profiler_state_on_fail
def test_get_samples():
    sampler = stack_sampler.get_stack_sampler()
    counter = SampleCounter()

    assert sys.getprofile() is None
    sampler.subscribe(counter.sample, desired_interval=0.001, use_async_context=True)
    assert sys.getprofile() is not None
    assert len(sampler.subscribers) == 1

    start = time.time()
    while time.time() < start + 1 and counter.count == 0:
        do_nothing()

    assert counter.count > 0

    assert sys.getprofile() is not None
    sampler.unsubscribe(counter.sample)
    assert sys.getprofile() is None

    assert len(sampler.subscribers) == 0


@flaky_in_ci
@tidy_up_profiler_state_on_fail
def test_multiple_samplers():
    sampler = stack_sampler.get_stack_sampler()
    counter_1 = SampleCounter()
    counter_2 = SampleCounter()

    sampler.subscribe(counter_1.sample, desired_interval=0.001, use_async_context=False)
    sampler.subscribe(counter_2.sample, desired_interval=0.001, use_async_context=False)

    assert len(sampler.subscribers) == 2

    start = time.time()
    while time.time() < start + 1 and counter_1.count == 0 and counter_2.count == 0:
        do_nothing()

    assert counter_1.count > 0
    assert counter_2.count > 0

    assert sys.getprofile() is not None

    sampler.unsubscribe(counter_1.sample)
    sampler.unsubscribe(counter_2.sample)

    assert sys.getprofile() is None

    assert len(sampler.subscribers) == 0


def test_multiple_samplers_async_error():
    sampler = stack_sampler.get_stack_sampler()

    counter_1 = SampleCounter()
    counter_2 = SampleCounter()

    sampler.subscribe(counter_1.sample, desired_interval=0.001, use_async_context=True)

    with pytest.raises(RuntimeError):
        sampler.subscribe(counter_2.sample, desired_interval=0.001, use_async_context=True)

    sampler.unsubscribe(counter_1.sample)


@flaky_in_ci
@tidy_up_profiler_state_on_fail
def test_multiple_contexts():
    sampler = stack_sampler.get_stack_sampler()

    counter_1 = SampleCounter()
    counter_2 = SampleCounter()

    context_1 = contextvars.copy_context()
    context_2 = contextvars.copy_context()

    assert sys.getprofile() is None
    assert len(sampler.subscribers) == 0
    context_1.run(
        sampler.subscribe, target=counter_1.sample, desired_interval=0.001, use_async_context=True
    )
    context_2.run(
        sampler.subscribe, target=counter_2.sample, desired_interval=0.001, use_async_context=True
    )

    assert sys.getprofile() is not None
    assert len(sampler.subscribers) == 2

    start = time.time()
    while time.time() < start + 1 and counter_1.count == 0 and counter_2.count == 0:
        do_nothing()

    assert counter_1.count > 0
    assert counter_2.count > 0

    assert sys.getprofile() is not None

    context_1.run(sampler.unsubscribe, counter_1.sample)
    context_2.run(sampler.unsubscribe, counter_2.sample)

    assert sys.getprofile() is None

    assert len(sampler.subscribers) == 0


def test_same_callback_twice_error():
    sampler = stack_sampler.get_stack_sampler()

    counter = SampleCounter()

    sampler.subscribe(counter.sample, desired_interval=0.001, use_async_context=False)

    with pytest.raises(ValueError):
        sampler.subscribe(counter.sample, desired_interval=0.001, use_async_context=False)

    sampler.unsubscribe(counter.sample)


def test_timing_thread_preference_changes_without_interval_change(monkeypatch):
    sampler = stack_sampler.get_stack_sampler()
    default = SampleCounter()
    threaded = SampleCounter()
    timers = []
    original = stack_sampler.setstatprofile

    def record_timer(*args, **kwargs):
        if "timer_type" in kwargs:
            timers.append(kwargs["timer_type"])
        return original(*args, **kwargs)

    monkeypatch.setattr(stack_sampler, "setstatprofile", record_timer)
    sampler.subscribe(default.sample, desired_interval=0.001, use_async_context=False)
    sampler.subscribe(
        threaded.sample, desired_interval=0.001, use_timing_thread=True, use_async_context=False
    )
    sampler.unsubscribe(threaded.sample)
    sampler.unsubscribe(default.sample)

    assert len(timers) == 3
    assert timers[1] == "walltime_thread"
    assert timers[2] == timers[0]
    assert timers[0] != "walltime_thread"


@tidy_up_profiler_state_on_fail
def test_failed_subscription_rolls_back_state():
    sampler = stack_sampler.get_stack_sampler()
    counter_1 = SampleCounter()
    counter_2 = SampleCounter()

    sampler.subscribe(
        counter_1.sample,
        desired_interval=0.001,
        use_timing_thread=False,
        use_async_context=False,
    )
    active_profile = sys.getprofile()

    try:
        with pytest.raises(ValueError, match="different timing thread preferences"):
            sampler.subscribe(
                counter_2.sample,
                desired_interval=0.001,
                use_timing_thread=True,
                use_async_context=True,
            )

        assert [subscriber.target for subscriber in sampler.subscribers] == [counter_1.sample]
        assert stack_sampler.active_profiler_context_var.get() is None
        assert sys.getprofile() is active_profile
        assert sampler.current_sampling_interval == 0.001
    finally:
        sampler.unsubscribe(counter_1.sample)
