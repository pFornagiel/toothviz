// Page-side helpers of the render benchmark, evaluated in the ToothViz page
// over the DevTools protocol. Installs `window.__tvBench` once per page load
// and evaluates to true, so it can be chained in an expression:
// `(<this file>) && window.__tvBench.state().ready`.
(() => {
  if (window.__tvBench) return true;

  // Resolution of the grid used to find the 3D render tile with hitTest().
  const TILE_GRID_STEPS = 60;

  // The viewer keeps its NiiVue instance in a React ref (useRef). It is found
  // by walking the React fibers of each canvas and looking at their hook
  // states for a ref whose `current` has a drawScene() method.
  function findNiivueInstances() {
    const found = [];
    const seen = new Set();
    for (const canvas of document.querySelectorAll("canvas")) {
      const fiberKey = Object.keys(canvas).find((key) => key.startsWith("__reactFiber$"));
      for (let fiber = fiberKey ? canvas[fiberKey] : null; fiber; fiber = fiber.return) {
        for (let hook = fiber.memoizedState; hook && typeof hook === "object"; hook = hook.next) {
          const ref = hook.memoizedState;
          const nv = ref && typeof ref === "object" && "current" in ref ? ref.current : null;
          if (nv && typeof nv.drawScene === "function" && !seen.has(nv)) {
            seen.add(nv);
            found.push({ nv, canvas });
          }
        }
      }
    }
    return found;
  }

  // StrictMode and hot reloading can leave destroyed instances in old fibers,
  // so prefer the one whose volume renderer is ready.
  function findNiivue() {
    const found = findNiivueInstances();
    return found.find((f) => f.nv.view?.volumeRenderer?.isReady) ?? found[0] ?? null;
  }

  // Bounding box of the 3D render tile in CSS pixels, viewport coordinates.
  function renderTileBox(nv, canvas) {
    const rect = canvas.getBoundingClientRect();
    const toDeviceX = canvas.width / rect.width;
    const toDeviceY = canvas.height / rect.height;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    let hits = 0;
    for (let i = 0; i <= TILE_GRID_STEPS; i++) {
      for (let j = 0; j <= TILE_GRID_STEPS; j++) {
        const x = (rect.width * i) / TILE_GRID_STEPS;
        const y = (rect.height * j) / TILE_GRID_STEPS;
        if (nv.view.hitTest(x * toDeviceX, y * toDeviceY)?.isRender) {
          hits++;
          minX = Math.min(minX, x);
          maxX = Math.max(maxX, x);
          minY = Math.min(minY, y);
          maxY = Math.max(maxY, y);
        }
      }
    }
    if (!hits) return null;
    return {
      x: rect.left + minX,
      y: rect.top + minY,
      width: maxX - minX,
      height: maxY - minY,
      fractionOfCanvas: hits / (TILE_GRID_STEPS + 1) ** 2,
    };
  }

  // Wrap drawScene() once per instance to time its CPU side while recording.
  function timeDrawCalls(bench, nv) {
    if (bench.timedInstance === nv) return;
    const drawScene = nv.drawScene.bind(nv);
    nv.drawScene = (...args) => {
      const started = performance.now();
      const result = drawScene(...args);
      if (bench.recording) bench.drawDurations.push(performance.now() - started);
      return result;
    };
    bench.timedInstance = nv;
  }

  const bench = {
    recording: false,
    frameTimes: [], // requestAnimationFrame timestamps, ms
    drawDurations: [], // drawScene() CPU time, ms
    timedInstance: null,

    state() {
      const found = findNiivue();
      if (!found) return { ready: false, reason: "no NiiVue instance" };
      const { nv, canvas } = found;
      const rect = canvas.getBoundingClientRect();
      const volumes = nv.volumes?.length ?? 0;
      return {
        ready: Boolean(nv.view?.volumeRenderer?.isReady) && volumes > 0,
        volumes,
        dims: nv.volumes?.[0]?.dims?.slice(1, 4) ?? null,
        canvasCss: [Math.round(rect.width), Math.round(rect.height)],
        canvasPx: [canvas.width, canvas.height],
        devicePixelRatio: window.devicePixelRatio,
        window: [window.innerWidth, window.innerHeight],
      };
    },

    renderTile() {
      const found = findNiivue();
      return found?.nv.view ? renderTileBox(found.nv, found.canvas) : null;
    },

    glInfo() {
      const found = findNiivue();
      const gl = found?.nv.gl ?? found?.canvas.getContext("webgl2");
      if (!gl) return null;
      const debugInfo = gl.getExtension("WEBGL_debug_renderer_info");
      return {
        vendor: gl.getParameter(debugInfo ? debugInfo.UNMASKED_VENDOR_WEBGL : gl.VENDOR),
        renderer: gl.getParameter(debugInfo ? debugInfo.UNMASKED_RENDERER_WEBGL : gl.RENDERER),
      };
    },

    startRecording() {
      bench.frameTimes = [];
      bench.drawDurations = [];
      bench.recording = true;
      const found = findNiivue();
      if (found) timeDrawCalls(bench, found.nv);
      const onFrame = (timestamp) => {
        if (!bench.recording) return;
        bench.frameTimes.push(timestamp);
        requestAnimationFrame(onFrame);
      };
      requestAnimationFrame(onFrame);
    },

    stopRecording() {
      bench.recording = false;
      return { frameTimes: bench.frameTimes, drawDurations: bench.drawDurations };
    },
  };

  window.__tvBench = bench;
  return true;
})()
