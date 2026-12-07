"use strict";

document.querySelectorAll("[data-queue-live]").forEach((status) => {
  const updatesUrl = status.dataset.updatesUrl;
  let revision = status.dataset.revision;
  let count = Number(status.dataset.count || 0);

  const refreshQueueStatus = async () => {
    try {
      const response = await fetch(updatesUrl, {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      if (!response.ok) throw new Error(`Queue refresh failed (${response.status}).`);

      const data = await response.json();
      const nextCount = data.open_reports + data.flagged_content;
      if (data.revision !== revision || nextCount !== count) {
        window.location.reload();
        return;
      }
      status.textContent = `Queue is up to date. ${nextCount} item${nextCount === 1 ? "" : "s"} need review.`;
      revision = data.revision;
      count = nextCount;
    } catch (error) {
      status.textContent = "Automatic queue refresh failed. Reload the page to retry.";
      console.error(error);
    }
  };

  window.setInterval(refreshQueueStatus, 10000);
});
