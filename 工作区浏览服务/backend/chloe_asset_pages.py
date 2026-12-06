"""Page Chloe asset cards after filtering their catalog records."""
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Callable

from fastapi import Query, Request

from backend.chloe_asset_adoptions import adoption_counts
from backend.services.read_views import view_response, views
from project_resources import reuse_read_indexes


class AssetPage:
    def __init__(
        self,
        page: Annotated[int | None, Query(ge=1)] = None,
        page_size: Annotated[int, Query(ge=1, le=60)] = 12,
        available: bool = False,
        require_media: bool = False,
        form: str = '',
        types: Annotated[list[str] | None, Query()] = None,
        ids: Annotated[list[str] | None, Query()] = None,
        models: Annotated[list[str] | None, Query()] = None,
        search: str = '',
    ):
        self.page = page
        self.page_size = page_size
        self.available = available
        self.require_media = require_media
        self.form = form
        self.types = set(types or ())
        self.ids = ids
        self.models = set(models or ())
        self.search = search.strip().casefold()


@dataclass
class AssetRow:
    id: str
    card: Callable[[], dict]
    status: str = ''
    has_media: bool = False
    form: str | None = None
    type: str | None = None
    models: tuple = ()
    types: tuple[str, ...] = ()
    search_text: str = ''

    @property
    def filter_types(self):
        return self.types or ((self.type,) if self.type else ())


def respond_asset_page(request: Request, space, endpoint, options: AssetPage, build, *, folders, scope=None, categories=(), source_snapshot=None):
    rows, revision = views.read((space.api, endpoint, scope), folders, build, source_snapshot=source_snapshot)
    if options.page is None or options.available or options.ids is not None:
        return view_response(request, revision, partial(asset_page, rows, options, categories))
    adoptions = adoption_counts(space.root)
    if adoptions is None:
        return view_response(request, revision, partial(asset_page, rows, options, categories))
    counts, adoption_revision = adoptions

    def page_with_adoptions():
        page = asset_page(rows, options, categories)
        page['items'] = [{**card, 'adoptionCount': counts.get(card['id'], 0)}
                         for card in page['items']]
        return page

    return view_response(request, revision+adoption_revision, page_with_adoptions)


def asset_page(rows, options: AssetPage, categories=()):
    eligible = [
        row for row in rows
        if (not options.available or row.status == '可用')
        and (not options.require_media or row.has_media)
        and (not options.models or options.models.intersection(row.models))
        and (not options.form or (row.form == '套装') == (options.form == '套装'))
        and (options.form != '单件' or not options.available or row.form == '单件')
    ]
    with reuse_read_indexes():
        if options.ids is not None:
            by_id = {row.id: row for row in eligible}
            return [by_id[key].card() for key in options.ids if key in by_id]
        filtered = [row for row in eligible if (not options.types or options.types.intersection(row.filter_types))
                    and options.search in row.search_text.casefold()]
        if options.page is None:
            return [row.card() for row in filtered]
        types = categories or sorted({kind for row in eligible for kind in row.filter_types})
        total = len(filtered)
        size = options.page_size
        page = min(options.page, max(1, (total + size - 1) // size))
        start = (page - 1) * size
        return {'items': [row.card() for row in filtered[start:start + size]],
                'total': total, 'page': page, 'page_size': size, 'types': types}
