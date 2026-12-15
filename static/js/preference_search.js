(() => {
    "use strict";

    const input = document.getElementById("settings-search");
    const cards = document.querySelectorAll("#settings-links [data-search-terms]");
    const count = document.getElementById("settings-count");
    const found = document.getElementById("settings-found");
    const empty = document.getElementById("settings-empty");

    function filterSettings() {
        const words = input.value.toLowerCase().normalize("NFKD")
            .replace(/\p{M}/gu, "").split(/[\s-]+/).filter(Boolean);
        let matches = 0;
        for (const card of cards) {
            card.hidden = !words.every(word => card.dataset.searchTerms.includes(word));
            if (!card.hidden) matches += 1;
        }
        count.textContent = String(matches);
        found.hidden = matches === 0;
        empty.hidden = matches > 0;
    }

    input.addEventListener("input", filterSettings);
    window.addEventListener("pageshow", filterSettings);
})();
