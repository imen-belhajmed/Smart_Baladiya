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

## Événements et sujets tendance du forum

Les discussions et commentaires contenant un indice d'événement ainsi qu'une date sont proposés aux modérateurs comme événements potentiels. Ces suggestions ne sont jamais publiées automatiquement : un modérateur vérifie les informations, puis peut promouvoir la suggestion au calendrier des événements ou la rejeter. Dans la section « Événements à venir », les événements visibles sont classés selon leur engagement : 3 points par commentaire visible et 1 point par « J'aime » sur l'événement ou ses commentaires, puis par date de début en cas d'égalité. Les compteurs et le classement sont recalculés à chaque chargement de la page. La page dédiée aux événements reste classée par date de début.

Le tableau de bord du forum classe les sujets sur les sept derniers jours : une discussion visible vaut 2 points, un commentaire visible 3 points et chaque « J'aime » récent sur une discussion ou un commentaire vaut 1 point. Un membre ne peut aimer qu'une fois chaque contenu ; il peut retirer son « J'aime ». Les suggestions d'événements restent visibles uniquement aux modérateurs tant qu'elles ne sont pas confirmées.

## Configuration de Groq

Les fonctions d'IA des incidents et la vérification secondaire des discussions/commentaires utilisent Groq. Copiez les variables suivantes dans votre fichier `.env` local et ajoutez votre clé depuis la console Groq (`https://console.groq.com/keys`) :

```dotenv
GROQ_API_KEY=votre_cle_groq
GROQ_MODERATION_MODEL=qwen/qwen3.8-27b
GROQ_VISION_MODEL=qwen/qwen3.8-27b
FORUM_AI_MODERATION_ENABLED=True
FORUM_AI_MODERATION_MIN_CONFIDENCE=70
```

La modération IA du forum reste désactivée par défaut. Les règles locales, y compris le détecteur de texte probablement aléatoire, s'exécutent d'abord ; Groq n'est consulté que si elles n'ont rien signalé et si l'option est activée. La discussion ou le commentaire concerné (jusqu'à 5 000 caractères, avec le titre d'une discussion) et des nombres agrégés d'avertissements/bans antérieurs sont alors envoyés à Groq pour évaluation. Les photos d'incidents sont également envoyées au modèle visuel lorsqu'une clé est configurée. Vérifiez les conditions de confidentialité, de conservation et de facturation de Groq avant l'activation.

Une recommandation IA ne masque, ne modifie ni ne supprime le contenu et n'applique jamais d'avertissement ou de ban. Elle apparaît dans la file de modération pour décision humaine. Pour analyser aussi le contenu déjà publié après activation :

```powershell
uv run manage.py scan_forum_moderation --limit 100
```

La commande parcourt les discussions approuvées non encore évaluées, puis les commentaires approuvés non encore évalués. Elle attend cinq secondes entre les appels Groq pour limiter les erreurs de quota ; ajustez ce délai avec `--delay`. Utilisez `--limit` pour contrôler le volume, `--batch-size` pour régler la taille de lecture en base de données, et vérifiez le nombre d'échecs affiché à la fin.