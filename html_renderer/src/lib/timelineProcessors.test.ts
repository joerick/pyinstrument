import { describe, expect, it } from "vitest";
import Frame, { SELF_TIME_FRAME_IDENTIFIER } from "./model/Frame";
import { applyProcessors } from "./model/modelUtil";
import type { ViewOptionsTimeline } from "./settings";
import { timelineProcessors } from "./timelineProcessors";

const context = {shortenPath: (a: string) => a, sysPrefixes: [], precision: 0.001};

function options(overrides: Partial<ViewOptionsTimeline> = {}): ViewOptionsTimeline {
  return {
    removeImportlib: false,
    removeTracebackHide: false,
    removePyinstrument: false,
    removeIrrelevant: false,
    removeIrrelevantThreshold: 0.0001,
    aggregateRepeatedCalls: false,
    ...overrides,
  };
}

function exampleTimelineTree(): Frame {
  return new Frame({
    identifier: "root",
    time: 4,
    children: [
      {identifier: "a", time: 1, children: [{identifier: "x", time: 1}]},
      {identifier: "b", time: 1},
      {identifier: "a", time: 2, children: [{identifier: "y", time: 2}]},
    ],
  }, context);
}

describe("timelineProcessors", () => {
  it("keeps repeated calls separate by default", () => {
    const root = applyProcessors(exampleTimelineTree(), timelineProcessors(options()), {});

    expect(root?.children.map(c => c.identifier)).toEqual(["a", "b", "a"]);
    expect(root?.children.map(c => c.startTime)).toEqual([0, 1, 2]);
  });

  it("aggregates repeated calls when the option is enabled", () => {
    const root = applyProcessors(
      exampleTimelineTree(),
      timelineProcessors(options({aggregateRepeatedCalls: true})),
      {},
    );

    expect(root?.children.map(c => c.identifier)).toEqual(["a", "b"]);
    const a = root!.children[0];
    expect(a.time).toBe(3);
    // children are sorted by time spent, not start time
    expect(a.children.map(c => c.identifier)).toEqual(["y", "x"]);
  });

  it("lays aggregated frames out sequentially, so siblings never overlap", () => {
    const root = applyProcessors(
      exampleTimelineTree(),
      timelineProcessors(options({aggregateRepeatedCalls: true})),
      {},
    );

    // "a" has time 3 after aggregation, so "b" must start at 3, not at its
    // original wall-clock start time of 1
    expect(root?.children.map(c => c.startTime)).toEqual([0, 3]);
    const a = root!.children[0];
    expect(a.children.map(c => c.startTime)).toEqual([0, 2]);
  });

  it("lays self time out after the children", () => {
    const root = new Frame({
      identifier: "root",
      time: 4,
      children: [
        {identifier: "a", time: 1},
        {identifier: SELF_TIME_FRAME_IDENTIFIER, time: 3},
      ],
    }, context);

    const processed = applyProcessors(
      root,
      timelineProcessors(options({aggregateRepeatedCalls: true})),
      {},
    );

    // the self time frame is longer, so it sorts first, but it isn't drawn,
    // so "a" should still start at the left edge of its parent
    expect(processed!.children.find(c => c.identifier === "a")!.startTime).toBe(0);
  });

  it("applies the remove options through the same list", () => {
    const root = new Frame({
      identifier: "root",
      time: 2,
      children: [
        {identifier: "load\x00<frozen importlib._bootstrap>\x001", time: 1, children: [
          {identifier: "a", time: 1},
        ]},
        {identifier: "a", time: 1},
      ],
    }, context);

    const processed = applyProcessors(
      root,
      timelineProcessors(options({removeImportlib: true})),
      {},
    );

    expect(processed?.children.map(c => c.identifier)).toEqual(["a", "a"]);
  });
});
