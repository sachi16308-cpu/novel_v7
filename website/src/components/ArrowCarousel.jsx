import { Children, useEffect, useRef, useState } from "react";

export default function ArrowCarousel({
  children,
  className = "",
  itemClassName = "",
  label,
  previousLabel = `Previous ${label}`,
  nextLabel = `Next ${label}`,
  edgeGlow = false,
  stepByItem = false,
  carouselClassName = "",
  deferUntilVisible = false,
  deferHeight = 260,
}) {
  const carouselRef = useRef(null);
  const viewportRef = useRef(null);
  const trackRef = useRef(null);
  // Render rails immediately. The old intersection delay left lower shelves
  // blank until the reader scrolled; images still lazy-load normally.
  const [hasEntered, setHasEntered] = useState(true);
  const [offset, setOffset] = useState(0);
  const [maxOffset, setMaxOffset] = useState(0);
  const dragRef = useRef(null);
  const offsetRef = useRef(0);
  const suppressClickRef = useRef(false);
  const itemCount = Children.count(children);

  useEffect(() => {
    offsetRef.current = offset;
  }, [offset]);

  useEffect(() => {
    if (!deferUntilVisible || hasEntered) return undefined;
    const carousel = carouselRef.current;
    if (!carousel) return undefined;
    const reducedMotion = typeof window !== "undefined"
      && typeof window.matchMedia === "function"
      && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (typeof IntersectionObserver === "undefined" || reducedMotion) {
      setHasEntered(true);
      return undefined;
    }

    // Fail-safe: reveal even if the observer never fires (deep links, mobile
    // browsers with broken IntersectionObserver).
    const fallbackTimer = window.setTimeout(() => setHasEntered(true), 1500);
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        setHasEntered(true);
        observer.disconnect();
      }
    }, { rootMargin: "500px 0px" });
    observer.observe(carousel);
    return () => {
      window.clearTimeout(fallbackTimer);
      observer.disconnect();
    };
  }, [deferUntilVisible, hasEntered]);

  useEffect(() => {
    const viewport = viewportRef.current;
    const track = trackRef.current;
    if (!viewport) return undefined;
    if (!track) {
      setMaxOffset(0);
      return undefined;
    }

    const updateBounds = () => {
      const nextMax = Math.max(0, Math.ceil(track.scrollWidth - viewport.clientWidth));
      setMaxOffset(nextMax);
      setOffset((current) => Math.min(current, nextMax));
    };

    updateBounds();
    const raf = window.requestAnimationFrame(updateBounds);
    const t1 = window.setTimeout(updateBounds, 50);
    const t2 = window.setTimeout(updateBounds, 250);

    const observer = typeof ResizeObserver === "undefined"
      ? null
      : new ResizeObserver(updateBounds);
    observer?.observe(viewport);
    observer?.observe(track);
    window.addEventListener("resize", updateBounds);
    return () => {
      window.cancelAnimationFrame(raf);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      observer?.disconnect();
      window.removeEventListener("resize", updateBounds);
    };
  }, [hasEntered, itemCount, children]);

  function move(direction) {
    const viewport = viewportRef.current;
    const track = trackRef.current;
    if (!viewport || !track) return;
    const firstItem = track.querySelector(".arrow-carousel-item");
    const trackStyles = window.getComputedStyle(track);
    const gap = Number.parseFloat(trackStyles.columnGap || trackStyles.gap) || 0;
    const step = stepByItem && firstItem
      ? Math.round(firstItem.getBoundingClientRect().width + gap)
      : Math.max(180, Math.round(viewport.clientWidth * 0.8));
    const nextMax = Math.max(0, Math.ceil(track.scrollWidth - viewport.clientWidth));
    if (nextMax !== maxOffset) setMaxOffset(nextMax);
    setOffset((current) => Math.max(0, Math.min(nextMax, current + direction * step)));
  }

  function getStep() {
    const viewport = viewportRef.current;
    const track = trackRef.current;
    if (!viewport || !track) return 180;
    const firstItem = track.querySelector(".arrow-carousel-item");
    const trackStyles = window.getComputedStyle(track);
    const gap = Number.parseFloat(trackStyles.columnGap || trackStyles.gap) || 0;
    return stepByItem && firstItem
      ? Math.max(1, Math.round(firstItem.getBoundingClientRect().width + gap))
      : Math.max(180, Math.round(viewport.clientWidth * 0.8));
  }

  function snapOffset(value) {
    if (!stepByItem || !maxOffset) return Math.max(0, Math.min(maxOffset, value));
    const step = getStep();
    const snapped = Math.round(value / step) * step;
    return Math.max(0, Math.min(maxOffset, snapped));
  }

  function setDraggingClass(active) {
    const viewport = viewportRef.current;
    if (viewport) viewport.classList.toggle("is-dragging", active);
  }

  function handlePointerDown(event) {
    if (!maxOffset || (event.pointerType === "mouse" && event.button !== 0)) return;
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      startOffset: offset,
      lastX: event.clientX,
      lastTime: event.timeStamp,
      samples: [{ x: event.clientX, t: event.timeStamp }],
      velocity: 0,
      active: false,
      moved: false,
      horizontal: false,
    };
    suppressClickRef.current = false;
  }

  function applyTrackOffset(value) {
    const track = trackRef.current;
    if (track) track.style.transform = `translate3d(-${value}px, 0, 0)`;
  }

  function handlePointerMove(event) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    if (!drag.active) {
      if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
      if (Math.abs(dx) <= Math.abs(dy)) {
        // Vertical gesture: let the page scroll.
        dragRef.current = null;
        return;
      }
      drag.active = true;
      drag.horizontal = true;
      drag.moved = true;
      const track = trackRef.current;
      if (track) track.style.transition = "none";
      // Toggle the drag class directly so the whole rail does not re-render
      // (and stall) at the start of every swipe.
      setDraggingClass(true);
      try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* ignore */ }
    }
    event.preventDefault();
    drag.samples.push({ x: event.clientX, t: event.timeStamp });
    while (drag.samples.length > 2 && event.timeStamp - drag.samples[0].t > 90) {
      drag.samples.shift();
    }
    const first = drag.samples[0];
    const elapsed = Math.max(1, event.timeStamp - first.t);
    drag.velocity = (event.clientX - first.x) / elapsed;
    drag.lastX = event.clientX;
    drag.lastTime = event.timeStamp;
    // Move the track directly during the gesture. React state updates on every
    // touch move re-render every card in the rail and make the swipe stutter.
    const next = Math.max(0, Math.min(maxOffset, drag.startOffset - dx));
    drag.latest = next;
    offsetRef.current = next;
    applyTrackOffset(next);
    if (Math.abs(dx) > 10) suppressClickRef.current = true;
  }

  function finishPointerDrag(event) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragRef.current = null;
    if (!drag.active) return;
    try { event.currentTarget.releasePointerCapture(event.pointerId); } catch { /* ignore */ }
    const current = drag.latest ?? offsetRef.current;
    // Give short, quick flicks a little extra glide. Cap it so a fling never
    // jumps the whole rail past where the reader expects to land.
    // Swiping left gives a negative x velocity but must push the rail forward
    // (larger offset), so the glide term is the negated velocity.
    const momentum = Math.max(-maxOffset, Math.min(maxOffset, -drag.velocity * 220));
    const finalOffset = snapOffset(Math.max(0, Math.min(maxOffset, current + momentum)));
    const track = trackRef.current;
    // Re-enable the CSS transition while the track is still at the dragged
    // position, then move to the final offset in the next frame. This makes
    // the release glide and snap smoothly instead of jumping.
    setDraggingClass(false);
    if (track) track.style.transition = "";
    if (track) void track.offsetWidth;
    offsetRef.current = finalOffset;
    applyTrackOffset(finalOffset);
    setOffset(finalOffset);
  }

  function handleClickCapture(event) {
    if (!suppressClickRef.current) return;
    suppressClickRef.current = false;
    event.preventDefault();
    event.stopPropagation();
  }

  function keepFocusedItemVisible(event) {
    const viewport = viewportRef.current;
    const item = event.target.closest(".arrow-carousel-item");
    if (!viewport || !item) return;
    const viewportRect = viewport.getBoundingClientRect();
    const itemRect = item.getBoundingClientRect();
    if (itemRect.right > viewportRect.right) {
      setOffset((current) => Math.min(maxOffset, current + itemRect.right - viewportRect.right));
    } else if (itemRect.left < viewportRect.left) {
      setOffset((current) => Math.max(0, current - (viewportRect.left - itemRect.left)));
    }
  }

  const showControls = itemCount > 1;
  const canGoPrev = offset > 0;
  const canGoNext = offset < maxOffset;

  return (
    <div
      ref={carouselRef}
      className={`arrow-carousel${edgeGlow ? " arrow-carousel--glass-edges" : ""}${carouselClassName ? ` ${carouselClassName}` : ""}`}
      role="region"
      aria-label={label}
      aria-roledescription="carousel"
    >
      {edgeGlow && canGoPrev ? (
        <div className="arrow-carousel-edge-glow arrow-carousel-edge-glow--previous" aria-hidden="true" />
      ) : null}
      {edgeGlow && canGoNext ? (
        <div className="arrow-carousel-edge-glow arrow-carousel-edge-glow--next" aria-hidden="true" />
      ) : null}
      {showControls ? (
        <button
          type="button"
          className="arrow-carousel-control arrow-carousel-control--previous"
          aria-label={previousLabel}
          disabled={!canGoPrev}
          onClick={() => move(-1)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="m14.5 5-7 7 7 7" />
          </svg>
        </button>
      ) : null}
      <div
        className="arrow-carousel-viewport"
        ref={viewportRef}
        onFocusCapture={keepFocusedItemVisible}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishPointerDrag}
        onPointerCancel={finishPointerDrag}
        onDragStart={(event) => event.preventDefault()}
        onClickCapture={handleClickCapture}
      >
        {hasEntered ? (
          <div
            className={`arrow-carousel-track ${className}`.trim()}
            ref={trackRef}
            style={{ transform: `translate3d(-${offset}px, 0, 0)` }}
            draggable={false}
          >
            {Children.map(children, (child) => (
              <div className={`arrow-carousel-item ${itemClassName}`.trim()}>
                {child}
              </div>
            ))}
          </div>
        ) : (
          <div className="arrow-carousel-placeholder" style={{ minHeight: `${deferHeight}px` }} aria-hidden="true" />
        )}
      </div>
      {showControls ? (
        <button
          type="button"
          className="arrow-carousel-control arrow-carousel-control--next"
          aria-label={nextLabel}
          disabled={!canGoNext}
          onClick={() => move(1)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="m9.5 5 7 7-7 7" />
          </svg>
        </button>
      ) : null}
    </div>
  );
}
