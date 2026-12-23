# some tests for the renderer classes

from __future__ import annotations

import sys
import time
from unittest.mock import patch

import pytest

from pyinstrument import renderers
from pyinstrument.profiler import Profiler
from pyinstrument.session import Session

from .fake_time_util import fake_time

# utils

frame_renderer_classes: list[type[renderers.FrameRenderer]] = [
    renderers.ConsoleRenderer,
    renderers.JSONRenderer,
    renderers.PstatsRenderer,
    renderers.SpeedscopeRenderer,
]

parametrize_frame_renderer_class = pytest.mark.parametrize(
    "frame_renderer_class", frame_renderer_classes, ids=lambda c: c.__name__
)

# fixtures


def a():
    b()
    c()


def b():
    d()


def c():
    d()


def d():
    e()


def e():
    time.sleep(1)


@pytest.fixture(scope="module")
def profiler_session():
    with fake_time():
        profiler = Profiler()
        profiler.start()

        a()

        profiler.stop()
        return profiler.last_session


# tests


@parametrize_frame_renderer_class
def test_empty_profile(frame_renderer_class: type[renderers.FrameRenderer]):
    with Profiler() as profiler:
        pass
    profiler.output(renderer=frame_renderer_class())


@parametrize_frame_renderer_class
def test_timeline_doesnt_crash(
    profiler_session, frame_renderer_class: type[renderers.FrameRenderer]
):
    renderer = frame_renderer_class(timeline=True)
    renderer.render(profiler_session)


@parametrize_frame_renderer_class
def test_show_all_doesnt_crash(
    profiler_session, frame_renderer_class: type[renderers.FrameRenderer]
):
    renderer = frame_renderer_class(show_all=True)
    renderer.render(profiler_session)


def test_speedscope_renderer_reused_with_same_session(profiler_session):
    renderer = renderers.SpeedscopeRenderer()
    first_output = renderer.render(profiler_session)
    assert renderer.render(profiler_session) == first_output


@pytest.mark.parametrize("empty", [False, True])
def test_speedscope_renderer_reused_with_different_session(profiler_session, empty):
    session_data = profiler_session.to_json()
    session_data.update(
        frame_records=[] if empty else [(["other\x00other.py\x001"], 0.25)],
        start_call_stack=[],
        duration=0 if empty else 0.25,
        sample_count=0 if empty else 1,
        cpu_time=0 if empty else 0.25,
    )
    next_session = Session.from_json(session_data)

    renderer = renderers.SpeedscopeRenderer()
    renderer.render(profiler_session)
    assert renderer.render(next_session) == renderers.SpeedscopeRenderer().render(next_session)


@pytest.mark.parametrize("flat_time", ["self", "total"])
def test_console_renderer_flat_doesnt_crash(profiler_session, flat_time):
    renderer = renderers.ConsoleRenderer(flat=True, flat_time=flat_time)
    renderer.render(profiler_session)


def test_console_renderer_flat_total_time():
    def frame(name: str) -> str:
        return f"{name}\x00/app/main.py\x00{len(name)}"

    root = frame("<module>")
    session = Session(
        frame_records=[
            ([root, frame("a"), frame("shared")], 1.0),
            ([root, frame("b"), frame("shared")], 2.0),
            ([root, frame("recurse"), frame("recurse"), frame("recurse")], 1.0),
            (
                [
                    root,
                    frame("func_a"),
                    frame("func_b"),
                    frame("func_a"),
                    frame("func_b"),
                    frame("do_work"),
                ],
                1.0,
            ),
        ],
        start_time=0,
        duration=5.0,
        min_interval=0.001,
        max_interval=0.001,
        sample_count=4,
        start_call_stack=[root],
        target_description="test",
        cpu_time=5.0,
        sys_path=["/app"],
        sys_prefixes=[],
    )

    output = renderers.ConsoleRenderer(
        flat=True, flat_time="total", unicode=False, color=False, show_all=True
    ).render(session)
    times = {
        line.split()[1]: float(line.split()[0]) for line in output.splitlines() if "main.py" in line
    }

    # called from two places, so both calls count
    assert times["shared"] == pytest.approx(3.0)
    # recursive calls are inside the outermost one, so don't count again
    assert times["recurse"] == pytest.approx(1.0)
    # same with other frames in between the recursive calls
    assert times["func_a"] == pytest.approx(1.0)
    assert times["func_b"] == pytest.approx(1.0)
    assert times["do_work"] == pytest.approx(1.0)


@pytest.mark.parametrize("flat_time", ["self", "total"])
def test_console_renderer_flat_zero_duration(flat_time):
    # a profile with zero total time (see #302) must not divide by zero
    # when filtering insignificant frames in flat mode
    root = "<module>\x00/app/main.py\x001"
    session = Session(
        frame_records=[([root, "work\x00/app/main.py\x0010"], 0.0)],
        start_time=0,
        duration=0.0,
        min_interval=0.001,
        max_interval=0.001,
        sample_count=1,
        start_call_stack=[root],
        target_description="test",
        cpu_time=0.0,
        sys_path=["/app"],
        sys_prefixes=[],
    )

    output = renderers.ConsoleRenderer(flat=True, flat_time=flat_time).render(session)
    assert "<module>" in output

    output = renderers.ConsoleRenderer(
        flat=True, flat_time=flat_time, time="percent_of_total", show_all=True
    ).render(session)
    assert "work" in output


def test_html_renderer_resampling(capsys):
    # create a session with more than 100,000 samples
    frame_records = []
    # first 100,000 frames have almost no time in them
    frame_records += [("<module>\x00somemodule/__init__.py\x0012", 1e-9)] * 100_000
    # last frame has some time in it
    frame_records += [("a\x00b\x001", 1)]

    session = Session(
        duration=1.0001,
        start_time=0,
        frame_records=frame_records,
        sample_count=len(frame_records),
        min_interval=1e-9,
        max_interval=1e-9,
        start_call_stack=["<module>\x00somemodule/__init__.py\x0012"],
        target_description="test",
        cpu_time=1.0001,
        sys_path=sys.path,
        sys_prefixes=[],
    )

    renderer = renderers.HTMLRenderer()
    with patch("pyinstrument.session.Session._resample_frame_records") as mock_resample:
        renderer.render(session)

    captured = capsys.readouterr()
    assert "Resampled to" in captured.err
    assert mock_resample.called
