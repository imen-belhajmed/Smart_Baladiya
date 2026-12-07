document.querySelectorAll("[data-event-carousel]").forEach((carousel) => {
  const track = carousel.querySelector("[data-event-track]");
  const slides = Array.from(
    track?.querySelectorAll("[data-event-slide]") || [],
  );
  const section = carousel.closest(".upcoming-events-feed");
  const previous = section?.querySelector("[data-event-previous]");
  const next = section?.querySelector("[data-event-next]");

  if (!track || !slides.length || !previous || !next) {
    return;
  }

  let activeIndex = 0;

  const updateCarousel = () => {
    track.style.transform = `translateX(-${activeIndex * carousel.clientWidth}px)`;
    slides.forEach((slide, index) => {
      const isActive = index === activeIndex;
      slide.setAttribute("aria-hidden", String(!isActive));
      slide.toggleAttribute("inert", !isActive);
    });
    previous.disabled = activeIndex === 0;
    next.disabled = activeIndex === slides.length - 1;
  };

  previous.addEventListener("click", () => {
    if (activeIndex > 0) {
      activeIndex -= 1;
      updateCarousel();
    }
  });

  next.addEventListener("click", () => {
    if (activeIndex < slides.length - 1) {
      activeIndex += 1;
      updateCarousel();
    }
  });

  window.addEventListener("resize", updateCarousel);
  updateCarousel();
});
