import asyncio
import dataclasses
import inspect
import json
import time
from functools import partial
from typing import Generator, Optional

import pytest

from pyinstrument import Profiler, renderers
from pyinstrument.frame import AWAIT_FRAME_IDENTIFIER, OUT_OF_CONTEXT_FRAME_IDENTIFIER, Frame
from pyinstrument.renderers.speedscope import SpeedscopeEvent, SpeedscopeEventType, SpeedscopeFrame
from pyinstrument.session import Session
from pyinstrument.stack_sampler import AsyncState
from test.fake_time_util import fake_time

from .util import assert_never, busy_wait, dummy_session, flaky_in_ci

# Utilities #


def long_function_a():
    time.sleep(0.25)


def long_function_b():
    time.sleep(0.5)


class ClassWithMethods:
    def long_method(self):
        time.sleep(0.25)

    @staticmethod
    def long_static_method():
        time.sleep(0.25)

    @classmethod
    def long_class_method(cls):
        time.sleep(0.25)


# Tests #


def test_reuses_complete_frame_info_without_sharing_stacks():
    profiler = Profiler()
    frame = "run\x00file.py\x001\x01cFirst\x01l4"
    variants = [frame, frame.replace("First", "Second"), frame[:-1] + "5", frame + "\x01h1"]

    with fake_time():
        profiler.start()
        for info in variants:
            profiler._sampler_saw_call_stack([info], 0.1, None)
        profiler._sampler_saw_call_stack([frame.encode().decode()], 0.2, None)
        session = profiler.stop()

    records = session.frame_records
    assert records == [([info], 0.1) for info in variants] + [([frame], 0.2)]
    assert records[0][0][0] is records[-1][0][0]
    assert records[0][0] is not records[-1][0]
    records[0][0].clear()
    assert records[-1][0] == [frame]


@pytest.mark.parametrize(
    "mode, state, marker",
    [
        ("enabled", "out_of_context_awaited", AWAIT_FRAME_IDENTIFIER),
        ("strict", "out_of_context_awaited", AWAIT_FRAME_IDENTIFIER),
        ("strict", "out_of_context_unknown", OUT_OF_CONTEXT_FRAME_IDENTIFIER),
        ("enabled", "out_of_context_unknown", None),
        ("disabled", "out_of_context_awaited", None),
    ],
)
def test_reuses_frames_after_async_stack_selection(mode, state, marker):
    profiler = Profiler(async_mode=mode)
    frame = "run\x00file.py\x001"
    with fake_time():
        profiler.start()
        profiler._sampler_saw_call_stack([frame], 0.1, None)
        info = [frame.encode().decode()]
        profiler._sampler_saw_call_stack(["other"], 0.2, AsyncState(state, info))
        session = profiler.stop()

    stack, duration = session.frame_records[1]
    assert duration == 0.2
    assert info == [frame]
    if marker is None:
        assert stack == ["other"]
    else:
        assert stack == [frame, marker]
        assert stack[0] is session.frame_records[0][0][0]


def test_frame_cache_near_capacity_and_after_turnover(monkeypatch):
    monkeypatch.setattr("pyinstrument.profiler._MAX_FRAME_INFO_CACHE_ENTRIES", 3)
    profiler = Profiler()
    first = ["first", "second", "third"]
    with fake_time():
        profiler.start()
        profiler._sampler_saw_call_stack(first, 0.1, None)
        profiler._sampler_saw_call_stack([s.encode().decode() for s in reversed(first)], 0.2, None)
        profiler._sampler_saw_call_stack(["a", "b", "c", "d"], 0.3, None)
        profiler._sampler_saw_call_stack([first[0].encode().decode()], 0.4, None)
        profiler._sampler_saw_call_stack(["new"], 0.5, None)
        profiler._sampler_saw_call_stack(["new".encode().decode()], 0.6, None)
        session = profiler.stop()

    records = session.frame_records
    assert all(a is b for a, b in zip(records[0][0], reversed(records[1][0])))
    assert records[2] == (["a", "b", "c", "d"], 0.3)
    assert records[3][0][0] is first[0]
    assert records[4][0][0] is records[5][0][0]


def test_oversized_first_stack_does_not_fill_cache(monkeypatch):
    monkeypatch.setattr("pyinstrument.profiler._MAX_FRAME_INFO_CACHE_ENTRIES", 2)
    profiler = Profiler()
    frame = "run\x00file.py\x001"
    with fake_time():
        profiler.start()
        profiler._sampler_saw_call_stack(["a", "b", "c"], 0.1, None)
        assert profiler._active_session is not None
        assert profiler._active_session._frame_info_cache is None
        profiler._sampler_saw_call_stack([frame], 0.2, None)
        profiler._sampler_saw_call_stack([frame.encode().decode()], 0.3, None)
        session = profiler.stop()

    assert session.frame_records[0] == (["a", "b", "c"], 0.1)
    assert session.frame_records[1][0][0] is session.frame_records[2][0][0]


def test_frame_cache_is_local_to_a_recording():
    profiler = Profiler()
    frame = "run\x00file.py\x001"
    with fake_time():
        profiler.start()
        profiler._sampler_saw_call_stack([frame], 0.1, None)
        profiler._sampler_saw_call_stack([frame.encode().decode()], 0.2, None)
        assert profiler._active_session is not None
        assert profiler._active_session._frame_info_cache is None
        profiler._sampler_saw_call_stack([frame.encode().decode(), "leaf"], 0.25, None)
        profiler.stop()
        profiler.start()
        profiler._sampler_saw_call_stack([frame.encode().decode()], 0.3, None)
        session = profiler.stop()

    records = session.frame_records
    assert records[0][0][0] is records[1][0][0]
    assert records[0][0] is not records[1][0]
    assert records[0][0][0] is records[2][0][0]
    assert records[0][0][0] is not records[3][0][0]


def test_session_root_frame_with_no_start_call_stack():
    session = dummy_session()
    session.frame_records = [(["root\x00file.py\x001"], 0.1)]

    root_frame = session.root_frame()

    assert root_frame is not None
    assert root_frame.identifier == "root\x00file.py\x001"


def test_collapses_multiple_calls_by_default():
    profiler = Profiler()

    with fake_time():
        profiler.start()

        long_function_a()
        long_function_b()
        long_function_a()
        long_function_b()

        profiler.stop()

    text_output = profiler.output_text()
    print(text_output)

    # output should be something like:
    # 1.500 test_collapses_multiple_calls_by_default  test/test_profiler.py:25
    # |- 0.500 long_function_a  test/test_profiler.py:17
    # |- 0.500 long_function_b  test/test_profiler.py:20

    assert text_output.count("1.500 test_collapses_multiple_calls_by_default") == 1
    assert text_output.count("0.500 long_function_a") == 1
    assert text_output.count("1.000 long_function_b") == 1


def test_profiler_retains_multiple_calls():
    profiler = Profiler()

    with fake_time():
        profiler.start()

        long_function_a()
        long_function_b()
        long_function_a()
        long_function_b()

        profiler.stop()

    print(profiler.output_text())

    assert profiler.last_session
    frame = profiler.last_session.root_frame()
    assert frame
    assert frame.function == "test_profiler_retains_multiple_calls"
    assert len(frame.children) == 4


def test_two_functions():
    profiler = Profiler()

    with fake_time():
        profiler.start()

        long_function_a()
        long_function_b()

        profiler.stop()

    print(profiler.output_text())

    assert profiler.last_session

    frame = profiler.last_session.root_frame()

    assert frame
    assert frame.function == "test_two_functions"
    assert len(frame.children) == 2

    frame_b, frame_a = sorted(frame.children, key=lambda f: f.time, reverse=True)

    assert frame_a.function == "long_function_a"
    assert frame_b.function == "long_function_b"

    # busy CI runners can be slow to wake up from the sleep. So we relax the
    # ranges a bit
    assert frame_a.time == pytest.approx(0.25, abs=0.1)
    assert frame_b.time == pytest.approx(0.5, abs=0.2)


def test_class_methods():
    profiler = Profiler()

    with fake_time():
        profiler.start()

        obj = ClassWithMethods()
        obj.long_method()
        obj.long_class_method()
        obj.long_static_method()
        partial(obj.long_method)()

        profiler.stop()

    text_output = profiler.output_text()
    print(text_output)

    # output should be something like:
    # 1.000 test_class_methods  test/test_profiler.py:124
    # |- 0.500 ClassWithMethods.long_method  test/test_profiler.py:29
    # |  `- 0.500 FakeClock.sleep  test/fake_time_util.py:19
    # |- 0.250 ClassWithMethods.long_class_method  test/test_profiler.py:36
    # |  `- 0.250 FakeClock.sleep  test/fake_time_util.py:19
    # `- 0.250 long_static_method  test/test_profiler.py:32
    #    `- 0.250 FakeClock.sleep  test/fake_time_util.py:19
    assert text_output.count("0.500 ClassWithMethods.long_method") == 1
    assert text_output.count("0.250 ClassWithMethods.long_class_method") == 1
    assert text_output.count("0.250 long_static_method") == 1


def test_context_manager():
    with fake_time():
        with Profiler() as profiler:
            long_function_a()
            long_function_b()

    assert profiler.last_session
    frame = profiler.last_session.root_frame()
    assert frame
    assert frame.function == "test_context_manager"
    assert len(frame.children) == 2


def test_json_output():
    with fake_time():
        with Profiler() as profiler:
            long_function_a()
            long_function_b()

    output_data = profiler.output(renderers.JSONRenderer())

    output = json.loads(output_data)
    assert "root_frame" in output

    root_frame = output["root_frame"]

    assert root_frame["function"] == "test_json_output"
    assert len(root_frame["children"]) == 2


def test_speedscope_output():
    with fake_time():
        with Profiler() as profiler:
            long_function_a()
            long_function_b()

    output_data = profiler.output(renderers.SpeedscopeRenderer())

    output = json.loads(output_data)

    file_level_schema_fields = {
        "$schema",
        "name",
        "exporter",
        "activeProfileIndex",
        "profiles",
        "shared",
    }
    for file_field in file_level_schema_fields:
        assert file_field in output

    assert output["$schema"] == "https://www.speedscope.app/file-format-schema.json"
    assert "pyinstrument" in output["exporter"]
    assert output["activeProfileIndex"] is None
    assert "CPU profile" in output["name"]

    assert "frames" in output["shared"]
    speedscope_frame_list = output["shared"]["frames"]

    # Distinct functions called stores indices in key-value pairs because function
    # index lookup needed for Speedscope event list tests. Were we not testing
    # the event list, the distinct functions called could be stored as a tuple.
    distinct_functions_called = {
        "test_speedscope_output": 0,
        "long_function_a": 1,
        "sleep": 2,
        "long_function_b": 3,
    }
    assert len(speedscope_frame_list) == len(distinct_functions_called)
    speedscope_frame_fields = tuple(field.name for field in dataclasses.fields(SpeedscopeFrame))
    for function_name, frame_index in distinct_functions_called.items():
        for frame_field in speedscope_frame_fields:
            assert frame_field in speedscope_frame_list[frame_index]
        assert speedscope_frame_list[frame_index]["name"] == function_name

    speedscope_profile_list = output["profiles"]
    assert len(speedscope_profile_list) == 1
    speedscope_profile = speedscope_profile_list[0]
    speedscope_profile_fields = ("type", "name", "unit", "startValue", "endValue", "events")
    for profile_field in speedscope_profile_fields:
        assert profile_field in speedscope_profile

    # speedscope_profile["endValue"] is not tested because a fake_time mock
    # timer is used to replace time.time, and this mock causes session.duration
    # to differ from self._event_time just before exiting SpeedscopeRenderer.render
    assert speedscope_profile["type"] == "evented"
    assert speedscope_profile["unit"] == "seconds"
    assert speedscope_profile["startValue"] == 0.0

    output_event_tuple = (
        SpeedscopeEvent(
            SpeedscopeEventType.OPEN,
            0.0,
            distinct_functions_called["test_speedscope_output"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.OPEN,
            0.0,
            distinct_functions_called["long_function_a"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.OPEN,
            0.0,
            distinct_functions_called["sleep"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.CLOSE,
            0.25,
            distinct_functions_called["sleep"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.CLOSE,
            0.25,
            distinct_functions_called["long_function_a"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.OPEN,
            0.25,
            distinct_functions_called["long_function_b"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.OPEN,
            0.25,
            distinct_functions_called["sleep"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.CLOSE,
            0.75,
            distinct_functions_called["sleep"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.CLOSE,
            0.75,
            distinct_functions_called["long_function_b"],
        ),
        SpeedscopeEvent(
            SpeedscopeEventType.CLOSE,
            0.75,
            distinct_functions_called["test_speedscope_output"],
        ),
    )

    speedscope_event_list = speedscope_profile["events"]
    assert len(speedscope_event_list) == len(output_event_tuple)
    speedscope_event_fields = tuple(field.name for field in dataclasses.fields(SpeedscopeEvent))
    for event_index, speedscope_event in enumerate(speedscope_event_list):
        for event_field in speedscope_event_fields:
            assert event_field in speedscope_event

        assert speedscope_event["type"] == output_event_tuple[event_index].type.value
        assert speedscope_event["frame"] == output_event_tuple[event_index].frame
        assert speedscope_event["at"] == pytest.approx(output_event_tuple[event_index].at)


def test_empty_profile():
    with Profiler() as profiler:
        pass
    profiler.output(renderer=renderers.ConsoleRenderer())


@flaky_in_ci
def test_state_management():
    profiler = Profiler()

    assert profiler.last_session is None
    assert profiler.is_running == False

    profiler.start()

    assert profiler.last_session is None
    assert profiler.is_running == True

    busy_wait(0.1)

    profiler.stop()

    assert profiler.is_running == False
    assert profiler.last_session is not None
    assert profiler.last_session.duration == pytest.approx(0.1, rel=0.2)

    # test a second session, does it merge with the first?
    profiler.start()

    assert profiler.is_running == True
    busy_wait(0.1)

    profiler.stop()

    assert profiler.is_running == False

    assert profiler.last_session is not None
    assert profiler.last_session.duration == pytest.approx(0.2, rel=0.2)

    # test a reset
    profiler.reset()
    assert profiler.last_session is None

    # test a reset while running
    profiler.start()
    assert profiler.is_running == True
    profiler.reset()
    assert profiler.is_running == False
    assert profiler.last_session is None


@pytest.mark.parametrize(
    "profiler_method_name,renderer_class",
    [
        ("print", renderers.ConsoleRenderer),
        ("output_text", renderers.ConsoleRenderer),
        ("output_html", renderers.HTMLRenderer),
    ],
)
def test_profiler_convenience_methods_have_all_options_available(
    profiler_method_name, renderer_class
):
    method = getattr(Profiler, profiler_method_name)

    method_signature = inspect.signature(method)
    renderer_signature = inspect.signature(renderer_class)

    for name, parameter in renderer_signature.parameters.items():
        if name == "self":
            continue

        if profiler_method_name == "output_html" and name in {"timeline", "show_all"}:
            # these options have been deprecated
            continue

        assert name in method_signature.parameters, (
            f"Parameter {name} is missing from Profiler.{profiler_method_name}. {parameter}"
        )
        method_parameter = method_signature.parameters[name]

        if profiler_method_name == "print" and name in {"color", "unicode"}:
            # print has a mechanism of autodetecting these
            continue
        assert method_parameter.default == parameter.default, (
            f"Parameter {name} has a different default value in Profiler.{profiler_method_name}. {parameter}"
        )
        assert method_parameter.annotation == parameter.annotation, (
            f"Parameter {name} has a different annotation in Profiler.{profiler_method_name}. {parameter}"
        )


def test_profiler_raises_on_double_subscribe():
    profiler = Profiler(async_mode="disabled")
    profiler.start()
    with pytest.raises(ValueError) as e:
        profiler.start()
    assert "Profiler is already running" in str(e.value)
    profiler.stop()
