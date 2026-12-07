from django.urls import reverse

from .models import User


_CITIZEN_MODULES = (
    ("Administratif", "Mon espace administratif", "Déposez vos demandes et suivez leur traitement.", "▤", "demandes:accueil"),
    ("Proximité", "Incidents urbains", "Signalez un problème et consultez son avancement.", "⌖", "incidents:list"),
    ("Vie locale", "Marchés & permis", "Consultez les emplacements et gérez vos demandes de permis.", "⌂", "marches:list"),
    ("Communauté", "Forum & événements", "Participez aux discussions et aux événements locaux.", "◎", "forum:dashboard"),
    ("Information", "Actualités municipales", "Consultez les informations et alertes de la commune.", "◉", "actualites:list"),
)

_MODERATION_CARD = (
    "Communauté",
    "File de modération",
    "Examinez les signalements, contenus signalés et propositions d’événements.",
    "⚑",
    "forum:moderation-queue",
)

_AGENT_MODULES = (
    ("Administratif", "Demandes administratives", "Traitez les demandes des citoyens et suivez les délais.", "▤", "demandes:accueil"),
    ("Vie locale", "Marchés & vendeurs", "Gérez les emplacements, les demandes et les permis.", "⌂", "marches:list"),
    ("Proximité", "Signalements d’incidents", "Consultez et suivez les incidents signalés.", "⌖", "incidents:list"),
    ("Information", "Actualités & alertes", "Publiez les informations officielles de la commune.", "◉", "actualites:list"),
    ("Environnement", "Collecte des déchets", "Accédez au planning des tournées et aux conteneurs.", "↻", "collecte:route_list"),
)

_ADMIN_MODULES = _AGENT_MODULES + (
    ("Communauté", "Forum & événements", "Accédez à l’espace communautaire.", "◎", "forum:dashboard"),
)

_ROLE_MODULES = {
    User.Role.CITOYEN: _CITIZEN_MODULES,
    User.Role.COMMERCANT: (
        ("Vie locale", "Demander un permis", "Soumettez une demande de permis de marché depuis votre compte.", "⌂", "marches:soumettre_demande"),
    ),
    User.Role.AGENT: _AGENT_MODULES,
    User.Role.CONTROLEUR: (
        ("Vie locale", "Marchés", "Consultez les emplacements et les informations du marché.", "⌂", "marches:list"),
    ),
    User.Role.MODERATEUR: (
        ("Communauté", "Forum & événements", "Accédez aux discussions et aux événements locaux.", "◎", "forum:dashboard"),
    ),
    User.Role.COLLECTE: (
        ("Environnement", "Collecte des déchets", "Accédez à l’espace de collecte de votre équipe.", "↻", "collecte:route_list"),
    ),
}


def module_cards_for(user):
    if user.is_superuser or user.role == User.Role.ADMIN:
        modules = _ADMIN_MODULES
    else:
        modules = _ROLE_MODULES.get(user.role, ())

    if (
        user.is_active
        and (
            user.is_superuser
            or user.is_staff
            or user.role == User.Role.MODERATEUR
        )
    ):
        modules = modules + (_MODERATION_CARD,)

    return [
        {
            "category": category,
            "title": title,
            "description": description,
            "symbol": symbol,
            "url": reverse(url_name),
        }
        for category, title, description, symbol, url_name in modules
    ]
