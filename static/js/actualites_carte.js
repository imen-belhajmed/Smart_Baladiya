/**
 * Utilitaire de carte Leaflet pour le module Actualités & Alertes.
 * Utilise OpenStreetMap France (sans clé API ni blocage localhost)
 * avec repli automatique sur Esri World Street Map en cas d'erreur de tuiles.
 */
(function (global) {
    'use strict';

    function attacherTuiles(carte, onFallbackEchoue) {
        if (!carte || typeof L === 'undefined') {
            if (typeof onFallbackEchoue === 'function') onFallbackEchoue();
            return null;
        }

        const couchePrincipale = L.tileLayer(
            'https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png',
            {
                maxZoom: 19,
                subdomains: 'abc',
                attribution: '&copy; OpenStreetMap France &copy; OpenStreetMap',
            }
        );

        const coucheSecours = L.tileLayer(
            'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
            {
                maxZoom: 19,
                attribution: 'Tiles &copy; Esri',
            }
        );

        let erreursPrincipales = 0;
        let basculeSecours = false;
        let erreursSecours = 0;

        couchePrincipale.on('tileerror', function () {
            erreursPrincipales += 1;
            if (!basculeSecours && erreursPrincipales >= 2) {
                basculeSecours = true;
                if (carte.hasLayer(couchePrincipale)) {
                    carte.removeLayer(couchePrincipale);
                }
                coucheSecours.addTo(carte);
            }
        });

        coucheSecours.on('tileerror', function () {
            erreursSecours += 1;
            if (erreursSecours >= 2 && typeof onFallbackEchoue === 'function') {
                onFallbackEchoue();
            }
        });

        couchePrincipale.addTo(carte);
        return couchePrincipale;
    }

    global.SmartBaladiyaCarte = {
        attacherTuiles: attacherTuiles,
    };
})(window);
