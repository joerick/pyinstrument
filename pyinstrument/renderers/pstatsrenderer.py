from __future__ import annotations

import marshal
from typing import Any, Dict, Tuple

from pyinstrument import processors
from pyinstrument.frame import Frame
from pyinstrument.renderers.base import FrameRenderer, ProcessorList
from pyinstrument.session import Session

# pyright: strict

FrameKey = Tuple[str, int, str]
CallerValue = Tuple[float, int, float, float]
FrameValue = Tuple[float, int, float, float, Dict[FrameKey, CallerValue]]
StatsDict = Dict[FrameKey, FrameValue]


class PstatsRenderer(FrameRenderer):
    """
    Outputs a marshaled dict, containing processed frames in pstat format,
    suitable for processing by gprof2dot and snakeviz.
    """

    output_file_extension = "pstats"
    output_is_binary = True

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)

    def frame_key(self, frame: Frame) -> FrameKey:
        return (frame.file_path or "", frame.line_no or 0, frame.function)

    def render_frame(
        self,
        frame: Frame | None,
        stats: StatsDict,
        keys_on_stack: set[FrameKey] | None = None,
        edges_on_stack: set[tuple[FrameKey, FrameKey]] | None = None,
    ) -> None:
        if frame is None:
            return

        if keys_on_stack is None:
            keys_on_stack = set()
        if edges_on_stack is None:
            edges_on_stack = set()

        key = self.frame_key(frame)
        # like cProfile, a recursive call's time is already in the outer call's cumtime
        is_recursive = key in keys_on_stack

        if key not in stats:
            # create a new entry
            # being a statistical profiler, we don't know the exact call time or
            # number of calls, they're stubbed out
            call_time = -1
            number_calls = -1
            total_time = 0
            cumulative_time = 0
            callers: dict[FrameKey, CallerValue] = {}
        else:
            call_time, number_calls, total_time, cumulative_time, callers = stats[key]

        # update the total time and cumulative time
        total_time += frame.total_self_time
        if not is_recursive:
            cumulative_time += frame.time

        added_edge = None
        if frame.parent:
            parent_key = self.frame_key(frame.parent)
            if parent_key not in callers:
                p_call_time = -1
                p_number_calls = -1
                p_total_time = 0
                p_cumulative_time = 0
            else:
                p_call_time, p_number_calls, p_total_time, p_cumulative_time = callers[parent_key]

            p_total_time += frame.total_self_time
            # cProfile tracks recursion separately for each caller/callee pair.
            # In a -> a -> a, the first a -> a still contributes its full time.
            edge = (parent_key, key)
            if edge not in edges_on_stack:
                p_cumulative_time += frame.time
                edges_on_stack.add(edge)
                added_edge = edge

            callers[parent_key] = p_call_time, p_number_calls, p_total_time, p_cumulative_time

        stats[key] = (call_time, number_calls, total_time, cumulative_time, callers)

        if not is_recursive:
            keys_on_stack.add(key)
        for child in frame.children:
            if not child.is_synthetic:
                self.render_frame(child, stats, keys_on_stack, edges_on_stack)
        if added_edge is not None:
            edges_on_stack.remove(added_edge)
        if not is_recursive:
            keys_on_stack.remove(key)

    def render(self, session: Session):
        frame = self.preprocess(session.root_frame())

        stats: StatsDict = {}
        self.render_frame(frame, stats)

        # marshal.dumps returns bytes, so we need to decode it to a string
        # using surrogateescape
        return marshal.dumps(stats).decode(encoding="utf-8", errors="surrogateescape")

    def default_processors(self) -> ProcessorList:
        return [
            processors.remove_importlib,
            processors.remove_tracebackhide,
            processors.merge_consecutive_self_time,
            processors.aggregate_repeated_calls,
            processors.remove_irrelevant_nodes,
            processors.remove_unnecessary_self_time_nodes,
            processors.remove_first_pyinstrument_frames_processor,
        ]
