## Délais et notifications du module Demandes

L’estimation est calculée localement à partir du type de document, de la médiane des durées récentes et de la charge des agents actifs. Aucune donnée n’est envoyée à un service d’IA externe.

Pour déclencher manuellement les notifications des demandes en retard :

```powershell
uv run manage.py notifier_retards
```

Sous Windows, enregistrer la tâche planifiée qui lance cette commande toutes les 15 minutes :

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\register_demandes_notifications.ps1
```

La tâche s’exécute sous le compte Windows courant et lorsque cet utilisateur est connecté. Pour la supprimer :

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\unregister_demandes_notifications.ps1
```