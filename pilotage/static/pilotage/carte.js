(function () {
    var element = document.getElementById('donnees-points');
    if (!element || typeof L === 'undefined') { return; }
    var points = JSON.parse(element.textContent);

    document.querySelectorAll('.pl-pastille').forEach(function (p) {
        p.style.background = p.dataset.couleur;
    });

    // Couleur de chaque calque (la même que dans la légende)
    var couleurCalque = {};
    document.querySelectorAll('.calque-case').forEach(function (c) {
        var pastille = c.parentNode.querySelector('.pl-pastille');
        couleurCalque[c.value] = pastille ? pastille.dataset.couleur : '#315D7A';
    });

    var carte = L.map('carte-globale').setView([36.8065, 10.1815], 12);

    // Fond de carte principal : OpenStreetMap. Il refuse les requêtes sans
    // « Referer » (Django ne l'envoie pas par défaut) : on l'autorise ici.
    var osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        referrerPolicy: 'origin',
        attribution: '&copy; contributeurs <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    }).addTo(carte);

    // Fond de secours : si OpenStreetMap refuse encore, on bascule automatiquement.
    var secours = L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
        maxZoom: 19,
        subdomains: 'abcd',
        attribution: '&copy; contributeurs OpenStreetMap &copy; <a href="https://carto.com/attributions">CARTO</a>'
    });
    var erreurs = 0;
    osm.on('tileerror', function () {
        erreurs += 1;
        if (erreurs === 3 && carte.hasLayer(osm)) {
            carte.removeLayer(osm);
            secours.addTo(carte);
            secours.bringToBack();
        }
    });

    var groupes = {};
    function echapper(texte) {
        var d = document.createElement('div');
        d.textContent = texte;
        return d.innerHTML;
    }

    points.forEach(function (p) {
        if (!groupes[p.calque]) { groupes[p.calque] = L.layerGroup().addTo(carte); }
        var html = '<strong>' + echapper(p.titre) + '</strong><br>' + echapper(p.detail);
        if (p.url) { html += '<br><a href="' + encodeURI(p.url) + '">Ouvrir la fiche</a>'; }
        // Une seule couleur par calque (celle de la légende). L'état est dans la fenêtre au clic.
        L.circleMarker([p.lat, p.lng], {
            radius: 8, color: '#ffffff', weight: 2,
            fillColor: couleurCalque[p.calque] || '#315D7A', fillOpacity: 0.95
        }).bindPopup(html).addTo(groupes[p.calque]);
    });

    if (points.length) {
        carte.fitBounds(points.map(function (p) { return [p.lat, p.lng]; }), { padding: [40, 40], maxZoom: 15 });
    }

    var compteur = document.getElementById('total-affiche');
    function majCompteur() {
        var total = 0;
        document.querySelectorAll('.calque-case').forEach(function (c) {
            if (c.checked) { total += parseInt(c.dataset.nb, 10) || 0; }
        });
        if (compteur) { compteur.textContent = total; }
    }

    document.querySelectorAll('.calque-case').forEach(function (case_) {
        case_.addEventListener('change', function () {
            var groupe = groupes[case_.value];
            if (groupe) {
                if (case_.checked) { groupe.addTo(carte); } else { carte.removeLayer(groupe); }
            }
            majCompteur();
        });
    });
    majCompteur();
})();
