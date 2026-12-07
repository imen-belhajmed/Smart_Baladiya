document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-open-on-load]").forEach((dialog) => {
    dialog.showModal();
  });

  const openDialog = (id) => {
    const dialog = document.getElementById(id);
    if (dialog) {
      dialog.showModal();
      dialog.closest("article")?.querySelector(".forum-post-menu")?.removeAttribute("open");
    }
  };

  document.querySelectorAll("[data-open-forum-dialog]").forEach((button) => {
    button.addEventListener("click", () => openDialog(button.dataset.openForumDialog));
  });

  document.querySelectorAll("[data-open-moderation]").forEach((button) => {
    button.addEventListener("click", () => openDialog(button.dataset.openModeration));
  });

  document.querySelectorAll("[data-close-moderation], [data-close-forum-dialog]").forEach((button) => {
    button.addEventListener("click", () => {
      button.closest("dialog")?.close();
    });
  });

  document.querySelectorAll("[data-sanction-kind]").forEach((select) => {
    const form = select.closest("form");
    const duration = form?.querySelector("[data-sanction-duration]");
    const scopeWrapper = form?.querySelector("[data-sanction-scope-wrapper]");
    const scope = form?.querySelector("[data-sanction-scope]");

    const updateSanctionFields = () => {
      const isBan = select.value === "ban";
      if (duration) {
        duration.hidden = !isBan;
        duration.querySelectorAll("input, select, textarea").forEach((input) => {
          input.disabled = !isBan;
        });
      }
      if (scopeWrapper) {
        scopeWrapper.hidden = !isBan;
      }
      if (scope) {
        scope.disabled = !isBan;
        scope.required = isBan;
      }
    };

    select.addEventListener("change", updateSanctionFields);
    updateSanctionFields();
  });

  document.querySelectorAll(".moderation-action-form").forEach((form) => {
    const action = form.querySelector('[name="action"]');
    const reason = form.querySelector('select[name="reason"]');
    const details = form.querySelector('textarea[name="details"]');
    const reasonFields = form.querySelector("[data-moderation-reason-fields]");
    const editHelp = form.querySelector("[data-edit-content-help]");
    if (!action) {
      return;
    }

    const updateReasonRequirement = () => {
      const needsReason = action.value === "hide" || action.value === "delete";
      const isEdit = action.value === "edit";
      if (reason) {
        reason.required = needsReason;
      }
      if (reasonFields) {
        reasonFields.hidden = isEdit || action.value === "lock" || action.value === "unlock";
      }
      if (details) {
        details.required = isEdit;
        if (isEdit) {
          details.placeholder = "Enter the replacement discussion content";
        } else {
          details.placeholder = "Add any useful context";
        }
      }
      if (editHelp) {
        editHelp.hidden = !isEdit;
      }
    };

    action.addEventListener("change", updateReasonRequirement);
    updateReasonRequirement();
  });

  document.querySelectorAll("form[data-member-action-followup]").forEach((form) => {
    const followupDialog = document.getElementById(
      form.dataset.memberActionFollowup,
    );
    if (!followupDialog) {
      return;
    }

    form.addEventListener("submit", (event) => {
      if (form.dataset.memberFollowupConfirmed === "true") {
        return;
      }

      event.preventDefault();
      followupDialog.showModal();
    });

    const submitWithFollowup = (openMemberAction) => {
      if (openMemberAction) {
        let followupInput = form.querySelector('[name="open_member_action"]');
        if (!followupInput) {
          followupInput = document.createElement("input");
          followupInput.type = "hidden";
          followupInput.name = "open_member_action";
          form.append(followupInput);
        }
        followupInput.value = form.dataset.memberActionValue || "1";
        const commentId = form.dataset.memberActionCommentId;
        if (commentId) {
          let commentInput = form.querySelector(
            '[name="open_member_action_comment"]',
          );
          if (!commentInput) {
            commentInput = document.createElement("input");
            commentInput.type = "hidden";
            commentInput.name = "open_member_action_comment";
            form.append(commentInput);
          }
          commentInput.value = commentId;
        }
      }

      followupDialog.close();
      form.dataset.memberFollowupConfirmed = "true";
      form.requestSubmit();
    };

    followupDialog
      .querySelector("[data-apply-content-only]")
      .addEventListener("click", () => submitWithFollowup(false));
    followupDialog
      .querySelector("[data-apply-and-member-action]")
      .addEventListener("click", () => submitWithFollowup(true));
  });

  document.querySelectorAll("dialog").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) {
        dialog.close();
      }
    });
  });

  const lockDialog = createLockConfirmationDialog();
  let pendingLockForm;
  document.querySelectorAll("[data-requires-lock-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (form.dataset.lockConfirmed === "true") {
        delete form.dataset.lockConfirmed;
        return;
      }

      const action = form.querySelector('[name="action"]')?.value;
      if (action !== "lock" && action !== "unlock") {
        return;
      }

      event.preventDefault();
      pendingLockForm = form;
      const isLocking = action === "lock";
      const isLockingCommentReplies =
        form.dataset.lockTarget === "comment-replies";
      if (isLockingCommentReplies) {
        lockDialog.querySelector("[data-lock-confirm-title]").textContent =
          isLocking ? "Lock comment replies?" : "Unlock comment replies?";
        lockDialog.querySelector("[data-lock-confirm-message]").textContent =
          isLocking
            ? "Members will no longer be able to reply to this comment. Existing replies will remain visible."
            : "Members will be able to reply to this comment again.";
        lockDialog.querySelector("[data-confirm-lock]").textContent = isLocking
          ? "Lock replies"
          : "Unlock replies";
      } else {
        lockDialog.querySelector("[data-lock-confirm-title]").textContent =
          isLocking ? "Lock discussion?" : "Unlock discussion?";
        lockDialog.querySelector("[data-lock-confirm-message]").textContent =
          isLocking
            ? "Members will no longer be able to add comments. Existing comments will remain visible."
            : "Members will be able to add comments to this discussion again.";
        lockDialog.querySelector("[data-confirm-lock]").textContent = isLocking
          ? "Lock discussion"
          : "Unlock discussion";
      }
      lockDialog.showModal();
    });
  });

  lockDialog.querySelector("[data-confirm-lock]").addEventListener("click", () => {
    if (pendingLockForm) {
      const form = pendingLockForm;
      pendingLockForm = null;
      lockDialog.close();
      form.dataset.lockConfirmed = "true";
      form.requestSubmit();
    }
  });
});

function createLockConfirmationDialog() {
  const dialog = document.createElement("dialog");
  dialog.className = "forum-moderation-dialog forum-confirm-dialog";
  dialog.innerHTML = `
    <div class="forum-moderation-dialog-header">
      <h2 data-lock-confirm-title></h2>
      <button type="button" class="forum-dialog-close" data-close-forum-dialog aria-label="Close">×</button>
    </div>
    <div class="forum-moderation-dialog-body">
      <p data-lock-confirm-message></p>
      <div class="forum-dialog-actions">
        <button type="button" class="button secondary" data-close-forum-dialog>Cancel</button>
        <button type="button" class="button danger" data-confirm-lock>Confirm</button>
      </div>
    </div>`;
  document.body.append(dialog);
  dialog.querySelectorAll("[data-close-forum-dialog]").forEach((button) => {
    button.addEventListener("click", () => dialog.close());
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      dialog.close();
    }
  });
  return dialog;
}
