<script lang="ts">
  import { viewOptionsTimeline } from "../lib/settings";
  import { randomId } from "../lib/utils";
  const cid = randomId();
</script>

<div class="view-options-timeline">

  <div class="option-group">
    <div class="name">Remove frames</div>
    <div class="body">

      <div class="option">
        <input
          id={cid + "removeImportlib"}
          type="checkbox"
          bind:checked={$viewOptionsTimeline.removeImportlib}
        />
        <label for={cid + "removeImportlib"}> importlib machinery </label>
      </div>

      <div class="option">
        <input
          id={cid + "removeTracebackHide"}
          type="checkbox"
          bind:checked={$viewOptionsTimeline.removeTracebackHide}
        />
        <label for={cid + "removeTracebackHide"}>
          Frames declaring __traceback_hide__
        </label>
      </div>

      <div class="option">
        <input
          id={cid + "removePyinstrument"}
          type="checkbox"
          bind:checked={$viewOptionsTimeline.removePyinstrument}
        />
        <label for={cid + "removePyinstrument"}> pyinstrument frames </label>
      </div>
    </div>
  </div>

  <div class="option-group">
    <div class="name">Aggregate</div>
    <div class="body">

      <div class="option">
        <input
          id={cid + "aggregateRepeatedCalls"}
          type="checkbox"
          bind:checked={$viewOptionsTimeline.aggregateRepeatedCalls}
        />
        <label for={cid + "aggregateRepeatedCalls"}> Repeated calls </label>
        <div class="description">
          Adds together calls along the same call stack, like a flame graph.
          Frames are ordered by duration rather than start time.
        </div>
      </div>
    </div>
  </div>
</div>

<style lang="scss">
  .view-options-timeline {
    padding: 6px 9px;
  }
  .option {
    display: grid;
    grid-template-columns: auto 1fr;
    align-items: start;
    padding-left: 1px;
    margin-bottom: 3px;
    .description {
      font-size: 12px;
      color: #999;
      grid-column: 2/3;
    }
  }
</style>
