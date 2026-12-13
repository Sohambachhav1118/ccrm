"""A REST API over the same areas, filters, forms and roles as the screens.

Writes go through the screen's own form, so a rule added there holds here without being repeated.
"""
from django.core.files.uploadedfile import UploadedFile
from django.forms import BooleanField, model_to_dict
from django.http import Http404
from django.urls import reverse
from rest_framework import status
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .areas import AREAS, get_area
from .forms import form_for
from .listing import narrow
from .models import College
from .screens import signed_copy

ACTIONS = {"GET": "view", "HEAD": "view", "OPTIONS": "view", "POST": "add", "PATCH": "change"}


class SafeJSONParser(JSONParser):
    def parse(self, *args, **kwargs):
        try:
            return super().parse(*args, **kwargs)
        except RecursionError:
            raise ParseError("This is nested too deeply.") from None


PARSERS = [SafeJSONParser, FormParser, MultiPartParser]


class RoleAllows(BasePermission):
    def has_permission(self, request, view):
        return get_area(view.kwargs["slug"]).allows(request.user, ACTIONS.get(request.method, "delete"))


class Pages(PageNumberPagination):
    page_size = 25
    page_size_query_param = "size"
    max_page_size = 100


class Token(ObtainAuthToken):
    """Swap a username and password for a token. Limited, because it is where passwords get guessed."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token"
    parser_classes = PARSERS


class Root(APIView):
    def get(self, request):
        return Response({
            slug: request.build_absolute_uri(reverse("api-list", args=[slug]))
            for slug, area in AREAS.items() if area.allows(request.user, "view")
        })


def written(request, area, record):
    """One record as plain data."""
    found = {"id": record.pk}
    if area.slug != "colleges":
        found["college"] = {"id": record.college_id, "code": record.college.code, "name": record.college.name}
    for name in area.fields:
        field = record._meta.get_field(name)
        if name == "document":
            found[name] = {
                "name": record.document_name, "url": request.build_absolute_uri(reverse("api-document", args=[record.pk])),
            } if record.document else None
        elif field.is_relation:
            linked = getattr(record, name)
            found[name] = {"id": linked.pk, "name": str(linked)} if linked else None
        else:
            found[name] = getattr(record, name)
    if hasattr(record, "standing"):
        found["standing"] = record.standing
    if area.slug == "colleges":
        found["pulse"] = record.pulse
        found["pulse_factors"] = record.pulse_factors
    found["updated_at"] = record.updated_at.isoformat()
    return found


def as_typed(field, value):
    """What a person would have typed into this field, or None if the value is of the wrong kind."""
    if isinstance(field, BooleanField):
        fits = str(value).lower() in {"true", "false"}
    else:
        fits = isinstance(value, (str, int, float)) and not isinstance(value, bool)
    # Half of a surrogate pair is legal JSON but cannot be stored.
    return str(value) if fits and not any("\ud800" <= c <= "\udfff" for c in str(value)) else None


def save(request, area, record):
    """Lay what was sent over what is there, then let the form judge the whole record."""
    sent = request.data
    if not hasattr(sent, "items"):
        raise ValidationError({"detail": "Send one record as an object."})
    sent = dict(sent.items())
    files = {name: sent.pop(name) for name in list(sent) if isinstance(sent[name], UploadedFile)}
    sent.pop("college", None) if not record.pk else None
    seen = sent.pop("updated_at", None)
    if record.pk and not seen:
        raise ValidationError({"updated_at": "Send the updated_at you last read, so that no one's work is overwritten."})
    allowed = [name for name in area.fields if name != "document"]
    unknown = sorted((set(sent) - set(allowed)) | (set(files) - ({"document"} & set(area.fields))))
    if unknown:
        raise ValidationError({name: "This cannot be set here." for name in unknown})

    fields = form_for(area).base_fields
    typed, wrong = {}, []
    for name, value in sent.items():
        if value is None and not isinstance(fields[name], BooleanField):
            typed[name] = None  # clears the field
            continue
        typed[name] = as_typed(fields[name], value)
        if typed[name] is None:
            wrong.append(name)
    if wrong:
        raise ValidationError({name: "This is not the right kind of value." for name in wrong})

    form = form_for(area)({**model_to_dict(record, allowed), **typed, "seen": seen}, files, instance=record)
    if form.is_valid():
        record = form.save()
        record.refresh_from_db()  # saving recalculated the score
        return record
    if form.has_error("__all__", "conflict"):
        error = ValidationError({"detail": "Someone else has changed this record. Read it again, then retry."})
        error.status_code = status.HTTP_409_CONFLICT
        raise error
    raise ValidationError({("detail" if name == "__all__" else name): errors for name, errors in form.errors.items()})


class RecordList(APIView):
    permission_classes = [IsAuthenticated, RoleAllows]
    parser_classes = PARSERS

    def get(self, request, slug):
        area = get_area(slug)
        pages = Pages()
        links = {f.name for f in area.model._meta.concrete_fields if f.is_relation}
        rows = narrow(area, request.query_params, default_view="all").rows.select_related(*links)
        return pages.get_paginated_response(
            [written(request, area, record) for record in pages.paginate_queryset(rows, request, view=self)]
        )

    def post(self, request, slug):
        area = get_area(slug)
        record = area.model(**area.fixed)
        if slug != "colleges":
            given = str(request.data.get("college", "")) if hasattr(request.data, "get") else ""
            college = College.objects.filter(pk=given[:20]).first() if given.isdecimal() else None
            if college is None:
                raise ValidationError({"college": "Send the id of an existing college."})
            record.college = college
        record = save(request, area, record)
        return Response(written(request, area, record), status=status.HTTP_201_CREATED)


class RecordDetail(APIView):
    permission_classes = [IsAuthenticated, RoleAllows]
    parser_classes = PARSERS

    def find(self, area, pk, rows):
        record = rows.filter(pk=pk).first()
        if record is None:
            raise Http404
        return record

    def get(self, request, slug, pk):
        area = get_area(slug)
        return Response(written(request, area, self.find(area, pk, area.rows())))

    def patch(self, request, slug, pk):
        area = get_area(slug)
        record = self.find(area, pk, area.rows().select_for_update())
        return Response(written(request, area, save(request, area, record)))


class SignedCopy(APIView):
    """The file behind an MoU, for callers with a token."""

    permission_classes = [IsAuthenticated, RoleAllows]

    def get(self, request, slug, pk):
        return signed_copy(pk)
