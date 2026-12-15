(() => {
    "use strict";

    const main = document.getElementById("main-content");
    if (!main) return;

    const { showPassword, hidePassword } = document.currentScript.dataset;
    const passwords = main.querySelectorAll(
        'input[type="password"][autocomplete="current-password"],' +
        'input[type="password"][autocomplete="new-password"]'
    );

    // Toggle the existing control. Never copy a password to a second field.
    for (const field of passwords) {
        const label = field.labels?.[0]?.textContent.trim();
        if (!field.id || !label || !field.form) continue;
        field.spellcheck = false;
        field.setAttribute("autocapitalize", "none");
        field.setAttribute("autocorrect", "off");

        const button = document.createElement("button");
        button.type = "button";
        button.setAttribute("aria-controls", field.id);
        function setVisible(visible) {
            field.type = visible ? "text" : "password";
            const action = visible ? hidePassword : showPassword;
            button.textContent = action;
            button.setAttribute("aria-label", action + " — " + label);
        }
        const mask = () => setVisible(false);
        mask();
        button.addEventListener("click", () => setVisible(field.type === "password"));
        field.after(button);
        field.form.addEventListener("submit", mask);
        field.form.addEventListener("reset", mask);
        window.addEventListener("pagehide", mask);
        document.addEventListener("visibilitychange", () => {
            if (document.hidden) mask();
        });
    }

    // Django supplies aria-invalid and aria-describedby for bound errors.
    const invalid = main.querySelector(
        'form [aria-invalid="true"]:is(input:not([type="hidden"]),select,textarea):not(:disabled)'
    );
    if (invalid) {
        invalid.focus();
    } else {
        const errors = main.querySelector(".errorlist");
        if (errors) {
            errors.tabIndex = -1;
            errors.focus();
        }
    }
})();
