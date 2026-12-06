(() => {
    const form = document.querySelector("[data-signup-validation]");
    if (!form) return;

    form.noValidate = true;
    const notification = form.querySelector("#signup-notification");
    const fields = ["username", "email", "telephone", "password1", "password2"]
        .map((name) => form.querySelector(`[name="${name}"]`))
        .filter(Boolean);

    function errorFor(field) {
        const value = field.value.trim();
        if (field.name === "username") {
            if (!value) return "Le nom d’utilisateur est obligatoire.";
            if (value.length > 150) return "Le nom d’utilisateur ne peut pas dépasser 150 caractères.";
        }
        if (field.name === "email" && value && field.validity.typeMismatch) {
            return "Saisissez une adresse e-mail valide.";
        }
        if (field.name === "telephone" && value && !/^\+?[0-9][0-9\s().-]{6,13}$/.test(value)) {
            return "Saisissez un numéro valide, par exemple +216 12 345 678.";
        }
        if (field.name === "password1") {
            if (!field.value) return "Le mot de passe est obligatoire.";
            if (field.value.length < 8) return "Le mot de passe doit contenir au moins 8 caractères.";
        }
        if (field.name === "password2") {
            if (!field.value) return "Confirmez votre mot de passe.";
            if (field.value !== form.querySelector('[name="password1"]').value) {
                return "Les deux mots de passe ne correspondent pas.";
            }
        }
        return "";
    }

    function validate(field) {
        const message = errorFor(field);
        const parent = field.closest("p");
        let feedback = parent.querySelector(".field-validation-message");

        if (!feedback) {
            feedback = document.createElement("span");
            feedback.className = "field-validation-message";
            feedback.id = `validation-${field.name}`;
            parent.append(feedback);
        }

        feedback.textContent = message;
        feedback.hidden = !message;
        if (message) {
            field.setAttribute("aria-invalid", "true");
            const describedBy = new Set(
                (field.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean),
            );
            describedBy.add(feedback.id);
            field.setAttribute("aria-describedby", [...describedBy].join(" "));
        } else {
            field.removeAttribute("aria-invalid");
            const describedBy = (field.getAttribute("aria-describedby") || "")
                .split(/\s+/)
                .filter((id) => id && id !== feedback.id);
            if (describedBy.length) {
                field.setAttribute("aria-describedby", describedBy.join(" "));
            } else {
                field.removeAttribute("aria-describedby");
            }
        }

        return message;
    }

    function updateSummary(errors) {
        if (!errors.length) {
            notification.hidden = true;
            notification.textContent = "";
            return;
        }

        notification.hidden = false;
        notification.textContent = errors.length === 1
            ? "Un champ doit être corrigé avant l’inscription."
            : `${errors.length} champs doivent être corrigés avant l’inscription.`;
    }

    fields.forEach((field) => {
        field.addEventListener("blur", () => validate(field));
        field.addEventListener("input", () => {
            if (field.closest("p").querySelector(".errorlist")) {
                field.closest("p").querySelector(".errorlist").remove();
            }
            if (!notification.hidden) {
                updateSummary(fields.map(validate).filter(Boolean));
            } else if (field.matches(":focus")) {
                validate(field);
            }
        });
    });

    form.addEventListener("submit", (event) => {
        const invalidFields = fields.filter((field) => validate(field));
        if (!invalidFields.length) return;

        event.preventDefault();
        updateSummary(invalidFields.map((field) => field.name));
        invalidFields[0].focus();
    });
})();
