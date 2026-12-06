"""HTTP access to Chloe's publication adapter and its explicitly referenced media."""
from pathlib import Path
import sys
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from backend.chloe_production import workspace, video_card
from backend.chloe_thumbnails import IMAGE_EXTENSIONS, production_thumbnail, thumbnail_url
import project_resources as resources
from backend import chloe_overview  # Load the shared Chloe document reader.

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'.agents/skills/chloe-handoff/scripts'))
import chloe_publication_browser as publication

router = APIRouter(prefix='/publication-videos')
write_router = APIRouter(prefix='/publication-videos')
final_change_lock = Lock()


class FinalRename(BaseModel):
    name: str


@router.get('')
def listing(request: Request):
    space = workspace(request)
    try:
        with resources.reuse_read_indexes():
            return [{**item, 'card': video_card(space, item['project'])}
                    for item in publication.listing(space.root, space.api)]
    except (ValueError, KeyError, OSError) as error:
        raise HTTPException(409, '发布资料读取失败：'+str(error)) from error


@router.get('/{name}')
def detail(name: str, request: Request):
    space = workspace(request)
    try:
        with final_change_lock:
            result = publication.detail(space.root, name, space.api)
        for platform in result['adoptedCovers'] + result['materials']:
            for cover in platform['covers']:
                item = cover['media']
                if item and Path(item['name']).suffix.lower() in IMAGE_EXTENSIONS:
                    item['thumbnailUrl'] = thumbnail_url(item['url'])
        return result
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, OSError) as error:
        raise HTTPException(409, '发布资料读取失败：'+str(error)) from error


@write_router.post('/{name}/files', status_code=201)
def upload_final(name: str, request: Request, file: Annotated[UploadFile, File()]):
    space = workspace(request)
    try:
        return publication.import_final(space.root, name, file.filename, file.file)
    except FileExistsError as error:
        raise HTTPException(409, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, '成片录入失败：'+str(error)) from error
    except OSError as error:
        raise HTTPException(503, '成片录入失败：'+str(error)) from error


@router.get('/{name}/files/{key:path}')
def media(name: str, key: str, request: Request, download: bool = False, thumbnail: int | None = None):
    space = workspace(request)
    try:
        with final_change_lock:
            target = publication.media_file(space.root, name, key)
        if thumbnail is not None and not download:
            return production_thumbnail(space.runtime, target, thumbnail, request)
        return FileResponse(target, filename=target.name,
                            content_disposition_type='attachment' if download else 'inline',
                            headers={'X-Content-Type-Options': 'nosniff'})
    except (FileNotFoundError, ValueError) as error:
        raise HTTPException(404, str(error)) from error


@write_router.patch('/{name}/files/{key:path}')
def rename_final(name: str, key: str, change: FinalRename, request: Request):
    space = workspace(request)
    try:
        with final_change_lock:
            return publication.rename_final(space.root, name, key, change.name)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, FileExistsError) as error:
        raise HTTPException(409, str(error)) from error
    except OSError as error:
        raise HTTPException(503, '成片改名保存失败，请检查文件与项目资料是否可写。') from error


@write_router.delete('/{name}/files/{key:path}')
def delete_final(name: str, key: str, request: Request):
    space = workspace(request)
    try:
        with final_change_lock:
            publication.delete_final(space.root, name, key)
        return {'ok': True}
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, OSError) as error:
        raise HTTPException(409, '成片删除失败：'+str(error)) from error
