from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    CollectionAgent,
    CollectionPoint,
    CollectionRoute,
    CollectionTeam,
    Container,
    RouteStop,
    WasteType,
    Zone,
)


class CollectionRouteAccessTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.citizen = user_model.objects.create_user(
            username="route-citizen",
            password="test-password",
            role=user_model.Role.CITOYEN,
        )
        self.zone = Zone.objects.create(name="Centre", city="Tunis")
        self.waste_type = WasteType.objects.create(name="Recyclable")
        self.collection_point = CollectionPoint.objects.create(
            name="Place centrale",
            zone=self.zone,
        )
        self.container = Container.objects.create(
            code="CONT-1",
            collection_point=self.collection_point,
            waste_type=self.waste_type,
            capacity_liters=100,
            fill_level=75,
        )
        self.route = CollectionRoute.objects.create(
            name="Tournée centre",
            zone=self.zone,
            scheduled_date=timezone.localdate(),
        )
        self.stop = RouteStop.objects.create(
            route=self.route,
            container=self.container,
            order=1,
        )
        self.client.force_login(self.citizen)

    def test_citizen_can_view_routes_read_only(self):
        response = self.client.get(reverse("collecte:route_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.route.name)
        self.assertNotContains(
            response,
            reverse("collecte:route_update", args=[self.route.pk]),
        )

        response = self.client.get(
            reverse("collecte:route_detail", args=[self.route.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.route.name)
        self.assertContains(response, "Lecture seule")
        self.assertNotContains(
            response,
            reverse("collecte:mark_stop_collected", args=[self.stop.pk]),
        )

    def test_citizen_cannot_create_update_or_delete_routes(self):
        urls = [
            reverse("collecte:route_create"),
            reverse("collecte:route_update", args=[self.route.pk]),
            reverse("collecte:route_delete", args=[self.route.pk]),
        ]

        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_citizen_cannot_mark_a_route_stop_collected(self):
        response = self.client.post(
            reverse("collecte:mark_stop_collected", args=[self.stop.pk])
        )

        self.assertEqual(response.status_code, 403)
        self.stop.refresh_from_db()
        self.container.refresh_from_db()
        self.assertIsNone(self.stop.collected_at)
        self.assertEqual(self.container.fill_level, 75)

    def test_assigned_collection_agent_can_manage_route(self):
        user_model = get_user_model()
        agent_user = user_model.objects.create_user(
            username="route-agent",
            password="test-password",
            role=user_model.Role.COLLECTE,
        )
        agent = CollectionAgent.objects.create(
            user=agent_user,
            employee_id="COL-1",
        )
        team = CollectionTeam.objects.create(name="Équipe centre")
        team.members.add(agent)
        self.route.team = team
        self.route.save(update_fields=["team"])
        self.client.force_login(agent_user)

        response = self.client.get(
            reverse("collecte:route_update", args=[self.route.pk])
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            reverse("collecte:mark_stop_collected", args=[self.stop.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.stop.refresh_from_db()
        self.container.refresh_from_db()
        self.assertIsNotNone(self.stop.collected_at)
        self.assertEqual(self.container.fill_level, 0)
