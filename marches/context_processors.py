from .models import DemandePermis

def notifications_admin(request):
    if request.user.is_authenticated and getattr(request.user, 'est_agent', False):
        nb = DemandePermis.objects.filter(statut='en_attente').count()
        return {'nb_demandes_en_attente': nb}
    return {'nb_demandes_en_attente': 0}