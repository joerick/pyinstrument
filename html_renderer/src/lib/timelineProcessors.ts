import type Frame from "./model/Frame"
import { SELF_TIME_FRAME_IDENTIFIER } from "./model/Frame"
import {
    aggregate_repeated_calls,
    remove_first_pyinstrument_frames_processor,
    remove_importlib,
    remove_tracebackhide,
    type ProcessorFunction,
    type ProcessorOptions,
} from "./model/processors"
import type { ViewOptionsTimeline } from "./settings"

/**
 * Returns the processors that the timeline view applies to the frame tree,
 * according to the view options.
 */
export function timelineProcessors(viewOptions: ViewOptionsTimeline): ProcessorFunction[] {
    return [
        viewOptions.removeImportlib ? remove_importlib : null,
        viewOptions.removeTracebackHide ? remove_tracebackhide : null,
        viewOptions.aggregateRepeatedCalls ? aggregate_repeated_calls : null,
        viewOptions.removePyinstrument ? remove_first_pyinstrument_frames_processor : null,
        viewOptions.aggregateRepeatedCalls ? layout_frames_sequentially : null,
    ].filter(p => p !== null)
}

/**
 * Assigns new start times so that each frame starts where its previous
 * sibling ends, like a flame graph. Used after aggregate_repeated_calls,
 * whose summed durations no longer correspond to wall-clock start times.
 */
export function layout_frames_sequentially(frame: Frame | null, options: ProcessorOptions): Frame | null {
    if (!frame) {
        return null
    }

    frame.startTime = 0
    setChildStartTimes(frame)

    return frame
}

function setChildStartTimes(frame: Frame): void {
    // self time is not drawn, so put it after the children, leaving the gap
    // at the end like a flame graph, rather than in front of the children
    const isSelfTime = (f: Frame) => f.identifier === SELF_TIME_FRAME_IDENTIFIER
    const ordered = [
        ...frame.children.filter(f => !isSelfTime(f)),
        ...frame.children.filter(isSelfTime),
    ]
    let startTime = frame.startTime
    for (const child of ordered) {
        child.startTime = startTime
        startTime += child.time
        setChildStartTimes(child)
    }
}
