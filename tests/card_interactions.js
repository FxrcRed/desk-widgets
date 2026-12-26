// Exercise the shared bridge without native windows. Real layout and GL are tested by glass_smoke.
const assert = require("node:assert/strict");
const flush = () => new Promise(resolve => setImmediate(resolve));
class Handle extends EventTarget {
  dataset = {};
  closest() { return this.control; }
  setPointerCapture(id) { this.captured = id; }
  hasPointerCapture(id) { return this.captured === id; }
  releasePointerCapture() { this.captured = null; }
  emit(type, x = 0, pointerId = 1) {
    this.dispatchEvent(Object.assign(new Event(type), {clientX:x, clientY:0, pointerId, button:0}));
  }
}

const bar = new Handle(), edge = new Handle();
edge.dataset.resize = "se";
global.document = {getElementById: () => bar, querySelectorAll: () => [edge]};
global.window = global;
global.requestAnimationFrame = setImmediate;
global.cancelAnimationFrame = clearImmediate;
require("../desk_core/card_ui.js");

(async () => {
  const events = [];
  let begin, step;
  const bridge = {
    begin_pointer_op: (edge, seq) => new Promise(resolve => { events.push([edge, seq]); begin = resolve; }),
    step_pointer_op: () => new Promise(resolve => { events.push("step"); step = resolve; }),
    end_pointer_op: async seq => events.push(["end", seq]),
  };
  const finish = CardUI.bindPointer({api: () => bridge, busy: () => false, closeMenu() {},
    sync: () => events.push("sync"), toggle: () => events.push("toggle")});
  bar.control = true;
  bar.emit("pointerdown");
  bar.emit("pointermove", 10);
  bar.emit("dblclick");
  assert.equal(bar.captured, undefined);
  bar.control = false;
  bar.emit("pointerdown");
  bar.emit("pointermove", 3);
  bar.emit("pointermove", 7, 2);
  await flush();
  assert.deepEqual(events, []);
  bar.emit("pointermove", 4);
  bar.emit("pointermove", 6);
  await flush();
  assert.deepEqual(events, [["move", 1]]);
  begin(true);
  await flush();
  await flush();
  bar.emit("pointermove", 7);
  bar.emit("pointerup", 7, 2);
  assert.equal(bar.captured, 1);
  bar.emit("lostpointercapture");
  step({ok:true});
  await finish();
  assert.deepEqual(events, [["move", 1], "step", ["end", 1]]);
  edge.emit("pointerdown");
  await flush();
  window.onWidgetBlur();
  begin(true);
  await finish();
  assert.deepEqual(events.slice(-2), [["se", 2], ["end", 2]]);
  assert.equal(edge.captured, null);

  const results = [];
  window.onHostState = state => results.push(state.state_seq);
  const call = CardUI.stateActions(() => bridge, assert.fail);
  let done;
  const first = call(() => new Promise(resolve => { done = resolve; }));
  const second = call(async () => ({mode:"expanded", state_seq:2}));
  await flush();
  assert.deepEqual(results, []);
  done({mode:"compact", state_seq:1});
  await Promise.all([first, second]);
  assert.deepEqual(results, [1, 2]);
  assert(CardUI.stale(await first, await second));
  assert(CardUI.stale(await second, await second));
})().catch(error => { console.error(error); process.exitCode = 1; });
