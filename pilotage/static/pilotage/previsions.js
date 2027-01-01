(function () {
    var element = document.getElementById('donnees-graphique');
    var canvas = document.getElementById('graphique-incidents');
    if (!element || !canvas || typeof Chart === 'undefined') { return; }
    var donnees = JSON.parse(element.textContent);
    if (!donnees) { return; }
    new Chart(canvas, {
        type: 'line',
        data: {
            labels: donnees.labels,
            datasets: [
                { label: 'Historique', data: donnees.historique, borderColor: '#315D7A', backgroundColor: '#315D7A', tension: 0.25 },
                { label: 'Prévision', data: donnees.prevision, borderColor: '#B3372B', backgroundColor: '#B3372B', borderDash: [6, 6], tension: 0.25 }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { labels: { usePointStyle: true, boxWidth: 8, boxHeight: 8 } } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 }, title: { display: true, text: 'Incidents par mois' } } }
        }
    });
})();
