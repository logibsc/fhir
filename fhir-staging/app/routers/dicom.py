"""DICOM router proxying upload, QIDO-RS, WADO-RS, preview, and delete to Orthanc."""

from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile

from app.core.config import settings
from app.di.dependencies.staging_medical_record import (
    get_staging_medical_record_service,
)
from app.schemas.staging_medical_record.input import StagingMedicalRecordCreateSchema
from app.services.staging_medical_record import StagingMedicalRecordService

router = APIRouter(prefix="/dicom", tags=["DICOM"])


def _orthanc_auth() -> tuple[str, str] | None:
    orthanc = settings.orthanc
    if orthanc.auth_enabled and orthanc.username:
        return (orthanc.username, orthanc.password)
    return None


async def _orthanc_request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
    error_context: str,
) -> httpx.Response:
    orthanc = settings.orthanc
    base_url = orthanc.url.rstrip("/")
    async with httpx.AsyncClient(
        auth=_orthanc_auth(), timeout=orthanc.timeout_seconds
    ) as client:
        res = await client.request(
            method,
            f"{base_url}{path}",
            params=params,
            content=content,
            headers=headers,
        )

    if res.status_code != 200:
        raise HTTPException(
            status_code=res.status_code,
            detail=f"Orthanc {error_context}: {res.text}",
        )
    return res


@router.post("/upload")
async def upload_dicom_file(
    file: UploadFile = File(...),
    patient_id: int | None = Query(default=None),
    org_id: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    appointment_id: int | None = Query(default=None),
    encounter_id: int | None = Query(default=None),
    service_request_id: int | None = Query(default=None),
    diagnostic_report_id: int | None = Query(default=None),
    created_by: str | None = Query(default=None),
    create_staging_record: bool = Query(default=True),
    staging_medical_record_service: StagingMedicalRecordService = Depends(
        get_staging_medical_record_service
    ),
):
    """Forward a DICOM file to Orthanc's /instances endpoint and create a pending staging record."""
    dicom_bytes = await file.read()
    res = await _orthanc_request(
        "POST",
        "/instances",
        content=dicom_bytes,
        headers={"Content-Type": "application/dicom"},
        error_context=f"rejected {file.filename}",
    )
    orthanc_data = res.json()
    if not create_staging_record:
        return {"filename": file.filename, "orthanc": orthanc_data}

    instance_ref = orthanc_data.get("ID") or orthanc_data.get("ParentStudy")
    rec = await staging_medical_record_service.create_staging_medical_record(
        StagingMedicalRecordCreateSchema(
            attachment_content_type="application/dicom",
            attachment_title=file.filename,
            attachment_size=len(dicom_bytes),
            attachment_url=instance_ref,
            patient_id=patient_id,
            org_id=org_id,
            user_id=user_id,
            appointment_id=appointment_id,
            encounter_id=encounter_id,
            service_request_id=service_request_id,
            diagnostic_report_id=diagnostic_report_id,
            created_by=created_by,
            status="pending",
        )
    )
    return {
        "filename": file.filename,
        "orthanc": orthanc_data,
        "staging_record": staging_medical_record_service._to_plain(rec),
    }


@router.get("/studies")
async def search_studies(
    PatientID: str | None = Query(default=None),
    StudyInstanceUID: str | None = Query(default=None),
    AccessionNumber: str | None = Query(default=None),
    StudyDate: str | None = Query(default=None),
    limit: int | None = Query(default=None, ge=1),
    offset: int | None = Query(default=None, ge=0),
):
    """QIDO-RS study search proxying Orthanc's /dicom-web/studies endpoint."""
    params = {
        k: v
        for k, v in {
            "PatientID": PatientID,
            "StudyInstanceUID": StudyInstanceUID,
            "AccessionNumber": AccessionNumber,
            "StudyDate": StudyDate,
            "limit": limit,
            "offset": offset,
        }.items()
        if v is not None
    }
    res = await _orthanc_request(
        "GET",
        "/dicom-web/studies",
        params=params or None,
        error_context="study search failed",
    )
    return res.json()


@router.get("/studies/{study_uid}/series")
async def search_study_series(study_uid: str):
    """QIDO-RS series search for a study."""
    res = await _orthanc_request(
        "GET",
        f"/dicom-web/studies/{study_uid}/series",
        error_context=f"series search failed for study {study_uid}",
    )
    return res.json()


@router.get("/studies/{study_uid}/metadata")
async def get_study_metadata(study_uid: str):
    """WADO-RS study metadata retrieval."""
    res = await _orthanc_request(
        "GET",
        f"/dicom-web/studies/{study_uid}/metadata",
        error_context=f"metadata retrieval failed for study {study_uid}",
    )
    return res.json()


@router.get("/instances/{instance_id}/file")
async def download_instance_file(instance_id: str):
    """Download the raw .dcm binary for an Orthanc instance."""
    res = await _orthanc_request(
        "GET",
        f"/instances/{instance_id}/file",
        error_context=f"file download failed for instance {instance_id}",
    )
    return Response(content=res.content, media_type="application/dicom")


@router.get("/instances/{instance_id}/preview")
async def get_instance_preview(instance_id: str):
    """Return the rendered PNG preview for an Orthanc instance."""
    res = await _orthanc_request(
        "GET",
        f"/instances/{instance_id}/preview",
        error_context=f"preview failed for instance {instance_id}",
    )
    return Response(content=res.content, media_type="image/png")


@router.delete("/studies/{orthanc_study_id}")
async def delete_study(orthanc_study_id: str):
    """Delete a study from Orthanc by its Orthanc study ID."""
    res = await _orthanc_request(
        "DELETE",
        f"/studies/{orthanc_study_id}",
        error_context=f"delete failed for study {orthanc_study_id}",
    )
    return res.json()
