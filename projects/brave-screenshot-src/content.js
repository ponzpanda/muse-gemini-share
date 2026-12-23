(() => {
  const HOST_ID = "region-screenshot-host";
  let session = null;

  chrome.runtime.onMessage.addListener((message) => {
    if (message?.type === "region-screenshot:start") start();
  });

  function start() {
    document.getElementById(HOST_ID)?.remove();
    session?.destroy();
    session = createSession();
  }

  function createSession() {
    const host = document.createElement("div");
    host.id = HOST_ID;
    host.style.cssText = [
      "position:fixed",
      "inset:0",
      "z-index:2147483647",
      "margin:0",
      "padding:0",
      "border:0",
    ].join(";");
    const shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <style>
        :host { all: initial; }
        * { box-sizing: border-box; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
        .overlay {
          position: fixed; inset: 0; cursor: crosshair; touch-action: none;
          background: rgba(0, 0, 0, 0.25); user-select: none; -webkit-user-select: none;
        }
        .overlay.has-selection { background: transparent; }
        .hint {
          position: fixed; top: 16px; left: 50%; transform: translateX(-50%);
          padding: 8px 14px; border-radius: 999px; pointer-events: none;
          background: rgba(20, 20, 24, 0.92); color: #fff; font-size: 13px;
          box-shadow: 0 4px 18px rgba(0,0,0,.35); white-space: nowrap;
        }
        .selection {
          position: fixed; display: none; pointer-events: none;
          border: 2px solid #fb542b;
          box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.45);
        }
        .size {
          position: absolute; left: 0; top: -26px; padding: 2px 7px;
          border-radius: 4px; background: #fb542b; color: #fff;
          font-size: 12px; line-height: 18px; white-space: nowrap;
        }
        .handle {
          position: absolute; width: 12px; height: 12px; border-radius: 50%;
          background: #fff; border: 2px solid #fb542b; pointer-events: auto;
        }
        .handle[data-corner="nw"] { left: -7px; top: -7px; cursor: nwse-resize; }
        .handle[data-corner="ne"] { right: -7px; top: -7px; cursor: nesw-resize; }
        .handle[data-corner="sw"] { left: -7px; bottom: -7px; cursor: nesw-resize; }
        .handle[data-corner="se"] { right: -7px; bottom: -7px; cursor: nwse-resize; }
        .toolbar {
          position: fixed; display: none; gap: 6px; padding: 6px;
          border-radius: 10px; background: rgba(20, 20, 24, 0.95);
          box-shadow: 0 6px 24px rgba(0,0,0,.4);
        }
        .toolbar button {
          appearance: none; border: 0; border-radius: 7px; cursor: pointer;
          padding: 7px 13px; font-size: 13px; font-weight: 600;
          background: #33333b; color: #fff;
        }
        .toolbar button:hover { background: #454552; }
        .toolbar button.primary { background: #fb542b; }
        .toolbar button.primary:hover { background: #ff6a45; }
        .toolbar button:disabled { opacity: .55; cursor: wait; }
        .toast {
          position: fixed; bottom: 22px; left: 50%; transform: translateX(-50%);
          display: none; padding: 9px 16px; border-radius: 999px;
          background: rgba(20, 20, 24, 0.94); color: #fff; font-size: 13px;
          box-shadow: 0 4px 18px rgba(0,0,0,.35); pointer-events: none;
          white-space: nowrap;
        }
      </style>
      <div class="overlay"></div>
      <div class="selection">
        <div class="size"></div>
        <div class="handle" data-corner="nw"></div>
        <div class="handle" data-corner="ne"></div>
        <div class="handle" data-corner="sw"></div>
        <div class="handle" data-corner="se"></div>
      </div>
      <div class="hint">ドラッグで範囲を選択（Escでキャンセル）</div>
      <div class="toolbar">
        <button type="button" class="primary" data-action="copy">コピー</button>
        <button type="button" data-action="save">保存</button>
        <button type="button" data-action="retry">やり直し</button>
        <button type="button" data-action="cancel" aria-label="キャンセル">✕</button>
      </div>
      <div class="toast" role="status"></div>
    `;
    document.documentElement.appendChild(host);

    const overlay = shadow.querySelector(".overlay");
    const selectionEl = shadow.querySelector(".selection");
    const sizeEl = shadow.querySelector(".size");
    const hintEl = shadow.querySelector(".hint");
    const toolbar = shadow.querySelector(".toolbar");
    const toastEl = shadow.querySelector(".toast");
    const buttons = [...shadow.querySelectorAll("button")];

    let rect = null; // {x, y, w, h} in CSS pixels, viewport coordinates
    let drag = null; // {mode: "new"|"move"|"resize", corner?, startX, startY, orig}
    let busy = false;
    let destroyed = false;

    const clampX = (v) => Math.min(Math.max(v, 0), window.innerWidth);
    const clampY = (v) => Math.min(Math.max(v, 0), window.innerHeight);

    function normalize(x1, y1, x2, y2) {
      return {
        x: Math.min(x1, x2),
        y: Math.min(y1, y2),
        w: Math.abs(x2 - x1),
        h: Math.abs(y2 - y1),
      };
    }

    function render() {
      if (!rect || rect.w < 1 || rect.h < 1) {
        selectionEl.style.display = "none";
        toolbar.style.display = "none";
        overlay.classList.remove("has-selection");
        return;
      }
      overlay.classList.add("has-selection");
      selectionEl.style.display = "block";
      selectionEl.style.left = `${rect.x}px`;
      selectionEl.style.top = `${rect.y}px`;
      selectionEl.style.width = `${rect.w}px`;
      selectionEl.style.height = `${rect.h}px`;
      sizeEl.textContent = `${Math.round(rect.w)} × ${Math.round(rect.h)}`;
      sizeEl.style.top = rect.y < 30 ? "4px" : "-26px";

      if (!drag && rect.w >= 4 && rect.h >= 4) {
        toolbar.style.display = "flex";
        const tw = toolbar.offsetWidth;
        const th = toolbar.offsetHeight;
        let tx = rect.x + rect.w - tw;
        let ty = rect.y + rect.h + 10;
        if (ty + th > window.innerHeight - 8) ty = rect.y - th - 10;
        if (ty < 8) ty = Math.min(rect.y + 8, window.innerHeight - th - 8);
        tx = Math.min(Math.max(tx, 8), Math.max(8, window.innerWidth - tw - 8));
        toolbar.style.left = `${tx}px`;
        toolbar.style.top = `${ty}px`;
      } else {
        toolbar.style.display = "none";
      }
    }

    function resetSelection() {
      rect = null;
      drag = null;
      hintEl.style.display = "block";
      render();
    }

    function showToast(text, ms = 1800) {
      toastEl.textContent = text;
      toastEl.style.display = "block";
      setTimeout(() => {
        if (!destroyed) toastEl.style.display = "none";
      }, ms);
    }

    function finishWithToast(text) {
      overlay.remove();
      selectionEl.remove();
      hintEl.remove();
      toolbar.remove();
      showToast(text);
      setTimeout(destroy, 1900);
    }

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("resize", onResize);
      host.remove();
      if (session === api) session = null;
    }

    function onPointerDown(event) {
      if (busy || event.button !== 0) return;
      event.preventDefault();
      const x = clampX(event.clientX);
      const y = clampY(event.clientY);
      const corner = event.target?.dataset?.corner;

      if (corner && rect) {
        drag = { mode: "resize", corner, startX: x, startY: y, orig: { ...rect } };
      } else if (
        rect &&
        x >= rect.x && x <= rect.x + rect.w &&
        y >= rect.y && y <= rect.y + rect.h
      ) {
        drag = { mode: "move", startX: x, startY: y, orig: { ...rect } };
      } else {
        drag = { mode: "new", startX: x, startY: y, orig: null };
        rect = { x, y, w: 0, h: 0 };
      }
      hintEl.style.display = "none";
      try { overlay.setPointerCapture(event.pointerId); } catch { /* mouse still works without capture */ }
      render();
    }

    function onPointerMove(event) {
      const x = clampX(event.clientX);
      const y = clampY(event.clientY);

      if (!drag) {
        if (rect && x >= rect.x && x <= rect.x + rect.w && y >= rect.y && y <= rect.y + rect.h) {
          overlay.style.cursor = "move";
        } else {
          overlay.style.cursor = "crosshair";
        }
        return;
      }

      if (drag.mode === "new") {
        rect = normalize(drag.startX, drag.startY, x, y);
      } else if (drag.mode === "move") {
        const dx = x - drag.startX;
        const dy = y - drag.startY;
        rect = {
          ...drag.orig,
          x: Math.min(Math.max(drag.orig.x + dx, 0), window.innerWidth - drag.orig.w),
          y: Math.min(Math.max(drag.orig.y + dy, 0), window.innerHeight - drag.orig.h),
        };
      } else if (drag.mode === "resize") {
        const o = drag.orig;
        let x1 = o.x;
        let y1 = o.y;
        let x2 = o.x + o.w;
        let y2 = o.y + o.h;
        if (drag.corner.includes("w")) x1 = x;
        if (drag.corner.includes("e")) x2 = x;
        if (drag.corner.includes("n")) y1 = y;
        if (drag.corner.includes("s")) y2 = y;
        rect = normalize(x1, y1, x2, y2);
      }
      render();
    }

    function onPointerUp(event) {
      if (!drag) return;
      drag = null;
      if (!rect || rect.w < 4 || rect.h < 4) {
        resetSelection();
        return;
      }
      render();
    }

    async function captureBlob() {
      host.style.visibility = "hidden";
      try {
        await new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve))
        );
        await new Promise((resolve) => setTimeout(resolve, 60));

        const response = await chrome.runtime.sendMessage({
          type: "region-screenshot:capture",
        });
        if (!response?.ok) throw new Error(response?.error || "撮影に失敗しました");

        const img = new Image();
        await new Promise((resolve, reject) => {
          img.onload = resolve;
          img.onerror = () => reject(new Error("画像の読み込みに失敗しました"));
          img.src = response.dataUrl;
        });

        const scaleX = img.naturalWidth / window.innerWidth;
        const scaleY = img.naturalHeight / window.innerHeight;
        const sx = Math.round(rect.x * scaleX);
        const sy = Math.round(rect.y * scaleY);
        const sw = Math.max(1, Math.round(rect.w * scaleX));
        const sh = Math.max(1, Math.round(rect.h * scaleY));

        const canvas = document.createElement("canvas");
        canvas.width = sw;
        canvas.height = sh;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);

        const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
        if (!blob) throw new Error("PNGの生成に失敗しました");
        return blob;
      } finally {
        host.style.visibility = "";
      }
    }

    function filename() {
      const d = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      return `screenshot-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}.png`;
    }

    async function doAction(action) {
      if (busy) return;
      if (action === "cancel") return destroy();
      if (action === "retry") return resetSelection();
      if (!rect) return;

      busy = true;
      buttons.forEach((b) => (b.disabled = true));
      try {
        const blob = await captureBlob();
        if (action === "copy") {
          await navigator.clipboard.write([
            new ClipboardItem({ "image/png": blob }),
          ]);
          finishWithToast("クリップボードにコピーしました");
        } else {
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = filename();
          document.documentElement.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 4000);
          finishWithToast("PNGを保存しました");
        }
      } catch (error) {
        console.warn("範囲スクショに失敗:", error);
        busy = false;
        buttons.forEach((b) => (b.disabled = false));
        render();
        showToast(`失敗しました: ${error?.message || error}`, 3200);
      }
    }

    function onKeyDown(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        destroy();
      } else if (!busy && rect && (event.key === "Enter" || event.key.toLowerCase() === "c")) {
        event.preventDefault();
        void doAction("copy");
      } else if (!busy && rect && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void doAction("save");
      }
    }

    function onResize() {
      if (rect) {
        rect = {
          x: Math.min(rect.x, Math.max(0, window.innerWidth - 4)),
          y: Math.min(rect.y, Math.max(0, window.innerHeight - 4)),
          w: Math.min(rect.w, window.innerWidth),
          h: Math.min(rect.h, window.innerHeight),
        };
      }
      render();
    }

    overlay.addEventListener("pointerdown", onPointerDown);
    overlay.addEventListener("pointermove", onPointerMove);
    overlay.addEventListener("pointerup", onPointerUp);
    overlay.addEventListener("pointercancel", onPointerUp);
    // Handles sit above the overlay; route their pointerdown into the same flow,
    // then let the overlay (which captured the pointer) receive move/up.
    selectionEl.addEventListener("pointerdown", (event) => {
      if (event.target?.dataset?.corner) onPointerDown(event);
    });
    overlay.addEventListener("wheel", (e) => e.preventDefault(), { passive: false });
    overlay.addEventListener("contextmenu", (e) => e.preventDefault());
    toolbar.addEventListener("click", (event) => {
      const action = event.target?.dataset?.action;
      if (action) void doAction(action);
    });
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("resize", onResize);

    const api = { destroy };
    return api;
  }
})();
