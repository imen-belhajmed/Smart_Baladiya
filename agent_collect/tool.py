from __future__ import annotations

import json
from datetime import date
from typing import List, Optional

from django.db import transaction
from django.db.models import Q
from langchain.tools import tool, ToolRuntime
from pydantic import BaseModel, Field

from .models import (
    CollectionAgent,
    CollectionRoute,
    CollectionTeam,
    Container,
    RouteStop,
    Vehicle,
    Zone,
)
from .services import mark_stop_collected
from .client import llm

from langchain.messages import HumanMessage, SystemMessage, ToolMessage
from dataclasses import dataclass
# ---------------------------------------------------------------------------
# Pydantic Input Schemas
# ---------------------------------------------------------------------------
@dataclass
class Context:
    user_id: str



class RegisterVehicleInput(BaseModel):
    plate_number: str = Field(..., description="Unique vehicle license plate number.")
    capacity_kg: int = Field(..., ge=1, description="Vehicle load capacity in kilograms.")
    status: str = Field(
        default=Vehicle.Status.AVAILABLE,
        description="Vehicle status: 'available', 'on_route', 'maintenance', or 'retired'.",
    )


class ListTeamsInput(BaseModel):
    query: Optional[str] = Field(
        default=None,
        description="Optional search text matching team name or member employee_id.",
    )


class UpdateTeamInput(BaseModel):
    team_id: int = Field(..., description="ID of the CollectionTeam to update.")
    name: Optional[str] = Field(default=None, description="New name for the team.")
    member_employee_ids: Optional[List[str]] = Field(
        default=None,
        description="Optional list of CollectionAgent employee_ids to assign as team members.",
    )


class ListRoutesInput(BaseModel):
    scheduled_date: Optional[str] = Field(
        default=None, description="Filter by scheduled date (YYYY-MM-DD)."
    )
    status: Optional[str] = Field(
        default=None,
        description="Filter by status: 'planned', 'in_progress', 'completed', or 'cancelled'.",
    )
    zone_id: Optional[int] = Field(default=None, description="Filter by Zone ID.")
    agent_employee_id: Optional[str] = Field(
        default=None,
        description="Optional CollectionAgent employee_id to filter routes assigned to their teams.",
    )


class RouteStopInput(BaseModel):
    container_code: str = Field(..., description="Unique code of the Container to visit.")
    order: int = Field(..., ge=1, description="Visit order within the route (1-based).")
    urgency: int = Field(
        default=RouteStop.Urgency.NORMAL,
        ge=1,
        le=4,
        description="Urgency level: 1=Low, 2=Normal, 3=High, 4=Critical.",
    )


class CreateRouteInput(BaseModel):
    name: str = Field(..., description="Name of the collection route.")
    zone_id: int = Field(..., description="ID of the Zone for this route.")
    scheduled_date: str = Field(..., description="Scheduled date in YYYY-MM-DD format.")
    team_id: Optional[int] = Field(default=None, description="Optional CollectionTeam ID.")
    vehicle_id: Optional[int] = Field(default=None, description="Optional Vehicle ID.")
    status: str = Field(
        default=CollectionRoute.Status.PLANNED,
        description="Initial status: 'planned', 'in_progress', 'completed', or 'cancelled'.",
    )
    stops: List[RouteStopInput] = Field(
        default_factory=list,
        description="Optional list of initial RouteStops for this route.",
    )


class UpdateRouteInput(BaseModel):
    route_id: int = Field(..., description="ID of the CollectionRoute to update.")
    name: Optional[str] = Field(default=None, description="Updated route name.")
    zone_id: Optional[int] = Field(default=None, description="Updated Zone ID.")
    team_id: Optional[int] = Field(default=None, description="Updated CollectionTeam ID.")
    vehicle_id: Optional[int] = Field(default=None, description="Updated Vehicle ID.")
    scheduled_date: Optional[str] = Field(
        default=None, description="Updated scheduled date (YYYY-MM-DD)."
    )
    status: Optional[str] = Field(
        default=None,
        description="Updated status: 'planned', 'in_progress', 'completed', or 'cancelled'.",
    )
    stops: Optional[List[RouteStopInput]] = Field(
        default=None,
        description="If provided, replaces the route's stops with this list.",
    )


class ListContainersInput(BaseModel):
    zone_id: Optional[int] = Field(default=None, description="Filter by Zone ID.")
    status: Optional[str] = Field(
        default=None,
        description="Filter by status: 'ok', 'full', 'damaged', or 'out_of_service'.",
    )
    query: Optional[str] = Field(
        default=None,
        description="Search text matching container code, collection point name, or waste type name.",
    )


class MarkStopCollectedInput(BaseModel):
    stop_id: int = Field(..., description="ID of the RouteStop to mark as collected.")
    collected_kg: Optional[float] = Field(
        default=None, ge=0, description="Optional weight collected in kilograms."
    )
    notes: str = Field(default="", description="Optional notes about the collection.")


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@tool(args_schema=RegisterVehicleInput)
def register_vehicle(
    plate_number: str,
    capacity_kg: int,
    status: str = Vehicle.Status.AVAILABLE,
    
    
) -> str:
    """Register a new collection vehicle with its plate number, capacity in kg, and status."""
    try:
        valid_statuses = {choice[0] for choice in Vehicle.Status.choices}
        if status not in valid_statuses:
            return f"Error: Invalid vehicle status '{status}'. Must be one of {sorted(valid_statuses)}."
        if Vehicle.objects.filter(plate_number=plate_number).exists():
            return f"Error: A vehicle with plate number '{plate_number}' already exists."

        vehicle = Vehicle.objects.create(
            plate_number=plate_number,
            capacity_kg=capacity_kg,
            status=status,
        )
        return (
            f"Vehicle registered: id={vehicle.pk}, plate_number='{vehicle.plate_number}', "
            f"capacity_kg={vehicle.capacity_kg}, status='{vehicle.status}'."
        )
    except Exception as exc:
        return f"Error registering vehicle: {exc}"


@tool(args_schema=ListTeamsInput)
def list_collection_teams(query: Optional[str] = None) -> str:
    """List collection teams and their IDs, with an optional search filter by team name or member employee_id."""
    try:
        qs = CollectionTeam.objects.prefetch_related("members__user").order_by("name")
        if query:
            qs = qs.filter(
                Q(name__icontains=query) | Q(members__employee_id__icontains=query)
            ).distinct()

        teams = []
        for t in qs:
            teams.append(
                {
                    "id": t.pk,
                    "name": t.name,
                    "members": [
                        {
                            "employee_id": m.employee_id,
                            "name": m.user.get_full_name() or m.user.get_username(),
                        }
                        for m in t.members.all()
                    ],
                }
            )
        return json.dumps(teams, ensure_ascii=False)
    except Exception as exc:
        return f"Error listing collection teams: {exc}"


@tool(args_schema=UpdateTeamInput)
def update_collection_team(
    team_id: int,
    name: Optional[str] = None,
    member_employee_ids: Optional[List[str]] = None,
    
) -> str:
    """Update a collection team's name and/or its member collection agents."""
    try:
        team = CollectionTeam.objects.filter(pk=team_id).first()
        if not team:
            return f"Error: CollectionTeam with id={team_id} not found."

        with transaction.atomic():
            if name is not None:
                team.name = name
                team.save()
            if member_employee_ids is not None:
                agents = list(CollectionAgent.objects.filter(employee_id__in=member_employee_ids))
                found_ids = {a.employee_id for a in agents}
                missing = [eid for eid in member_employee_ids if eid not in found_ids]
                if missing:
                    return f"Error: CollectionAgent(s) not found for employee_id(s): {missing}."
                team.members.set(agents)

        members_str = ", ".join(team.members.values_list("employee_id", flat=True))
        return f"Team updated: id={team.pk}, name='{team.name}', members=[{members_str}]."
    except Exception as exc:
        return f"Error updating collection team: {exc}"


@tool(args_schema=ListRoutesInput)
def list_collection_routes(
    scheduled_date: Optional[str] = None,
    status: Optional[str] = None,
    zone_id: Optional[int] = None,
    agent_employee_id: Optional[str] = None,
) -> str:
    """List collection routes with optional filters for date, status, zone, or agent employee_id."""
    try:
        qs = CollectionRoute.objects.select_related("zone", "team", "vehicle").prefetch_related(
            "stops__container"
        )

        if agent_employee_id:
            qs = qs.filter(team__members__employee_id=agent_employee_id)
        if scheduled_date:
            parsed_date = date.fromisoformat(scheduled_date)
            qs = qs.filter(scheduled_date=parsed_date)
        if status:
            qs = qs.filter(status=status)
        if zone_id is not None:
            qs = qs.filter(zone_id=zone_id)

        routes = []
        for r in qs.distinct():
            routes.append(
                {
                    "id": r.pk,
                    "name": r.name,
                    "zone": str(r.zone),
                    "team": r.team.name if r.team else None,
                    "vehicle": r.vehicle.plate_number if r.vehicle else None,
                    "scheduled_date": r.scheduled_date.isoformat(),
                    "status": r.status,
                    "stop_count": r.stops.count(),
                }
            )
        return json.dumps(routes, ensure_ascii=False)
    except Exception as exc:
        return f"Error listing collection routes: {exc}"


@tool
def get_route_detail(route_id: int) -> str:
    """Get detailed information for a specific collection route, including its ordered stops."""
    try:
        route = (
            CollectionRoute.objects.select_related("zone", "team", "vehicle")
            .prefetch_related(
                "stops__container__collection_point",
                "stops__container__waste_type",
            )
            .filter(pk=route_id)
            .first()
        )
        if not route:
            return f"Error: CollectionRoute with id={route_id} not found."

        stops = []
        for s in route.stops.order_by("order"):
            stops.append(
                {
                    "stop_id": s.pk,
                    "order": s.order,
                    "container_code": s.container.code,
                    "collection_point": s.container.collection_point.name,
                    "waste_type": s.container.waste_type.name,
                    "fill_level": s.container.fill_level,
                    "urgency": s.get_urgency_display(),
                    "collected_at": s.collected_at.isoformat() if s.collected_at else None,
                    "collected_kg": float(s.collected_kg) if s.collected_kg is not None else None,
                    "notes": s.notes,
                }
            )

        data = {
            "id": route.pk,
            "name": route.name,
            "zone": str(route.zone),
            "team": route.team.name if route.team else None,
            "vehicle": route.vehicle.plate_number if route.vehicle else None,
            "scheduled_date": route.scheduled_date.isoformat(),
            "status": route.status,
            "can_edit": route.status
            not in [CollectionRoute.Status.COMPLETED, CollectionRoute.Status.CANCELLED],
            "can_delete": route.status
            in [CollectionRoute.Status.PLANNED, CollectionRoute.Status.CANCELLED],
            "stops": stops,
        }
        return json.dumps(data, ensure_ascii=False)
    except Exception as exc:
        return f"Error getting route detail: {exc}"


@tool(args_schema=CreateRouteInput)
def create_collection_route(
    name: str,
    zone_id: int,
    scheduled_date: str,
    team_id: Optional[int] = None,
    vehicle_id: Optional[int] = None,
    status: str = CollectionRoute.Status.PLANNED,
    stops: Optional[List[RouteStopInput]] = None,
) -> str:
    """Create a new collection route with optional team, vehicle, and initial stops."""
    try:
        zone = Zone.objects.filter(pk=zone_id).first()
        if not zone:
            return f"Error: Zone with id={zone_id} not found."

        team = CollectionTeam.objects.filter(pk=team_id).first() if team_id else None
        if team_id and not team:
            return f"Error: CollectionTeam with id={team_id} not found."

        vehicle = Vehicle.objects.filter(pk=vehicle_id).first() if vehicle_id else None
        if vehicle_id and not vehicle:
            return f"Error: Vehicle with id={vehicle_id} not found."

        parsed_date = date.fromisoformat(scheduled_date)

        with transaction.atomic():
            route = CollectionRoute.objects.create(
                name=name,
                zone=zone,
                team=team,
                vehicle=vehicle,
                scheduled_date=parsed_date,
                status=status,
            )
            for stop_data in stops or []:
                container = Container.objects.filter(code=stop_data.container_code).first()
                if not container:
                    raise ValueError(f"Container with code '{stop_data.container_code}' not found.")
                RouteStop.objects.create(
                    route=route,
                    container=container,
                    order=stop_data.order,
                    urgency=stop_data.urgency,
                )

        return (
            f"Collection route created: id={route.pk}, name='{route.name}', "
            f"scheduled_date={route.scheduled_date.isoformat()}, stops={route.stops.count()}."
        )
    except Exception as exc:
        return f"Error creating collection route: {exc}"


@tool(args_schema=UpdateRouteInput)
def update_collection_route(
    route_id: int,
    name: Optional[str] = None,
    zone_id: Optional[int] = None,
    team_id: Optional[int] = None,
    vehicle_id: Optional[int] = None,
    scheduled_date: Optional[str] = None,
    status: Optional[str] = None,
    stops: Optional[List[RouteStopInput]] = None,
) -> str:
    """Update an existing collection route (disallowed if status is completed or cancelled)."""
    try:
        route = CollectionRoute.objects.filter(pk=route_id).first()
        if not route:
            return f"Error: CollectionRoute with id={route_id} not found."

        if route.status in [CollectionRoute.Status.COMPLETED, CollectionRoute.Status.CANCELLED]:
            return (
                f"Error: Route '{route.name}' has status '{route.status}' and cannot be modified."
            )

        with transaction.atomic():
            if name is not None:
                route.name = name
            if zone_id is not None:
                zone = Zone.objects.filter(pk=zone_id).first()
                if not zone:
                    return f"Error: Zone with id={zone_id} not found."
                route.zone = zone
            if team_id is not None:
                team = CollectionTeam.objects.filter(pk=team_id).first()
                if not team:
                    return f"Error: CollectionTeam with id={team_id} not found."
                route.team = team
            if vehicle_id is not None:
                vehicle = Vehicle.objects.filter(pk=vehicle_id).first()
                if not vehicle:
                    return f"Error: Vehicle with id={vehicle_id} not found."
                route.vehicle = vehicle
            if scheduled_date is not None:
                route.scheduled_date = date.fromisoformat(scheduled_date)
            if status is not None:
                route.status = status
            route.save()

            if stops is not None:
                route.stops.all().delete()
                for stop_data in stops:
                    container = Container.objects.filter(code=stop_data.container_code).first()
                    if not container:
                        raise ValueError(
                            f"Container with code '{stop_data.container_code}' not found."
                        )
                    RouteStop.objects.create(
                        route=route,
                        container=container,
                        order=stop_data.order,
                        urgency=stop_data.urgency,
                    )

        return (
            f"Collection route updated: id={route.pk}, name='{route.name}', "
            f"status='{route.status}', stops={route.stops.count()}."
        )
    except Exception as exc:
        return f"Error updating collection route: {exc}"


@tool
def delete_collection_route(route_id: int) -> str:
    """Delete a collection route (only allowed when status is 'planned' or 'cancelled')."""
    try:
        route = CollectionRoute.objects.filter(pk=route_id).first()
        if not route:
            return f"Error: CollectionRoute with id={route_id} not found."

        if route.status not in [CollectionRoute.Status.PLANNED, CollectionRoute.Status.CANCELLED]:
            return (
                f"Error: Only 'planned' or 'cancelled' routes can be deleted "
                f"(current status: '{route.status}')."
            )

        route_name = route.name
        route.delete()
        return f"Collection route '{route_name}' (id={route_id}) deleted."
    except Exception as exc:
        return f"Error deleting collection route: {exc}"


@tool(args_schema=ListContainersInput)
def list_containers(
    zone_id: Optional[int] = None,
    status: Optional[str] = None,
    query: Optional[str] = None,
) -> str:
    """List containers ordered by fill level descending, with optional zone, status, or text filters."""
    try:
        qs = Container.objects.select_related("collection_point__zone", "waste_type").order_by(
            "-fill_level", "code"
        )

        if zone_id is not None:
            qs = qs.filter(collection_point__zone_id=zone_id)
        if status:
            qs = qs.filter(status=status)
        if query:
            qs = qs.filter(
                Q(code__icontains=query)
                | Q(collection_point__name__icontains=query)
                | Q(waste_type__name__icontains=query)
            )

        containers = []
        for c in qs:
            containers.append(
                {
                    "id": c.pk,
                    "code": c.code,
                    "collection_point": c.collection_point.name,
                    "zone": str(c.collection_point.zone),
                    "waste_type": c.waste_type.name,
                    "fill_level": c.fill_level,
                    "capacity_liters": c.capacity_liters,
                    "status": c.status,
                    "last_emptied_at": c.last_emptied_at.isoformat() if c.last_emptied_at else None,
                }
            )
        return json.dumps(containers, ensure_ascii=False)
    except Exception as exc:
        return f"Error listing containers: {exc}"


@tool
def mark_route_stop_collected(
    stop_id: int,
    collected_kg: Optional[float] = None,
    notes: str = "",
) -> str:
    """Mark a route stop as collected, record optional weight/notes, and reset its container to 0%."""
    try:
        stop = RouteStop.objects.select_related("route", "container").filter(pk=stop_id).first()
        if not stop:
            return f"Error: RouteStop with id={stop_id} not found."

        updated_stop = mark_stop_collected(stop, collected_kg=collected_kg, notes=notes)
        return (
            f"Stop #{updated_stop.order} (container '{updated_stop.container.code}') marked as "
            f"collected at {updated_stop.collected_at.isoformat()}. Container reset to 0% (status='ok')."
        )
    except Exception as exc:
        return f"Error marking stop collected: {exc}"

class LongTermMemory(BaseModel):
    user_name: Optional[str] = Field(default=None, description="The name of the user")
    
def _merge_memory(old: dict, new: dict) -> dict:
    """Merge new extracted data into existing memory without wiping old facts."""
    merged = dict(old)
    for key, value in new.items():
        if isinstance(value, list):
            merged[key] = list(dict.fromkeys([*old.get(key, []), *value]))  # union, keep order
        elif value is not None:
            merged[key] = value
    return merged

# Fixed: was `gllm` (undefined) -> `llm`
long_term_memory_structured_llm = llm.with_structured_output(LongTermMemory)

@tool
def store_memory(runtime: ToolRuntime[Context]) -> ToolMessage:
    """SAVE USER PROFILE AND LEARNING PREFERENCES TO MEMORY.

    CALL THIS TOOL IMMEDIATELY WHEN the user shares:
    - Name, username, or preferred nickname -> user_name
    - Favorite books -> favorite_books
    - Learning interests and favorite subjects -> preferences
    - Communication preferences (formal, casual, playful tone) -> tone
    - Learning style preferences (visual examples, step-by-step, stories) -> learning_style
    - Goals or areas they want to improve -> goals
    - Any persistent profile information for personalization

    Examples:
    "My name is Alex" --> user_name="Alex"
    "I love science and history" --> preferences=["science", "history"]
    "I prefer a casual tone" --> tone="casual"
    "I learn best with examples" --> learning_style="visual examples"
    """
    messages = runtime.state.get("messages", [])
    user_id = runtime.context.user_id
    namespace = (user_id, "memories")

    human_message = next((m for m in reversed(messages) if isinstance(m, HumanMessage)), None)
    if human_message is None:
        return ToolMessage(content="No user message to extract from.", tool_call_id=runtime.tool_call_id)

    clean_messages = [
        SystemMessage(content="Extract user preferences from this message."),
        HumanMessage(content=human_message.content),
    ]
    response: LongTermMemory = long_term_memory_structured_llm.invoke(clean_messages)

    existing = runtime.store.get(namespace, "a-memory")
    old_data = existing.value if existing else {}
    merged = _merge_memory(old_data, response.model_dump())

    runtime.store.put(namespace, "a-memory", merged)

    return ToolMessage(content="data stored inside the db", tool_call_id=runtime.tool_call_id)


@tool
def retrieve_memory(runtime: ToolRuntime[Context]) -> ToolMessage:
    """Retrieve user profile and learning preferences from memory.

    Call when user asks about their profile, preferences, or references past information.
    Returns stored user data including name, favorite books, interests, tone preference,
    learning style, and goals.
    """
    user_id = runtime.context.user_id
    namespace = (user_id, "memories")
    item = runtime.store.get(namespace, "a-memory")

    # Fixed: store.get returns an Item -> use .value; and the return was wrongly
    # indented inside the else block (returned None when no data existed).
    if item is None:
        content = "No profile data found."
    else:
        content = json.dumps(item.value, ensure_ascii=False)

    return ToolMessage(content=content, tool_call_id=runtime.tool_call_id)

TOOLS = [
    store_memory,
    retrieve_memory,
    register_vehicle,
    list_collection_teams,
    update_collection_team,
    list_collection_routes,
    get_route_detail,
    create_collection_route,
    update_collection_route,
    delete_collection_route,
    list_containers,
    mark_route_stop_collected,
]
