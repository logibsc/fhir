from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest


def _mock_orthanc_client(response: httpx.Response):
    mock_client = AsyncMock()
    mock_client.request.return_value = response
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=False)
    return mock_cm, mock_client


@pytest.mark.asyncio
async def test_upload_dicom_file_success(client):
    mock_response = httpx.Response(
        200,
        json={
            "ID": "inst-123",
            "ParentStudy": "study-1",
            "ParentSeries": "series-1",
            "Status": "Success",
        },
    )
    mock_cm, mock_client = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.post(
            "/api/v1/dicom/upload",
            files={"file": ("slice1.dcm", b"DICM-BYTES", "application/dicom")},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["filename"] == "slice1.dcm"
    assert body["orthanc"]["ID"] == "inst-123"
    mock_client.request.assert_awaited_once()


@pytest.mark.asyncio
async def test_upload_dicom_file_orthanc_error(client):
    mock_response = httpx.Response(400, text="Bad DICOM")
    mock_cm, _ = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.post(
            "/api/v1/dicom/upload",
            files={"file": ("bad.dcm", b"NOT-DICOM", "application/dicom")},
        )

    assert res.status_code == 400
    assert "Orthanc rejected bad.dcm" in res.text


@pytest.mark.asyncio
async def test_search_studies_success(client):
    mock_response = httpx.Response(
        200,
        json=[{"00100020": {"vr": "LO", "Value": ["PAT-1"]}}],
    )
    mock_cm, mock_client = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.get(
            "/api/v1/dicom/studies",
            params={"PatientID": "PAT-1", "limit": 10, "offset": 0},
        )

    assert res.status_code == 200
    assert res.json()[0]["00100020"]["Value"] == ["PAT-1"]
    _, kwargs = mock_client.request.call_args
    assert kwargs["params"] == {"PatientID": "PAT-1", "limit": 10, "offset": 0}


@pytest.mark.asyncio
async def test_search_study_series_success(client):
    mock_response = httpx.Response(
        200,
        json=[{"0020000E": {"vr": "UI", "Value": ["series-uid-1"]}}],
    )
    mock_cm, mock_client = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.get("/api/v1/dicom/studies/study-uid-1/series")

    assert res.status_code == 200
    assert res.json()[0]["0020000E"]["Value"] == ["series-uid-1"]
    args, _ = mock_client.request.call_args
    assert args[0] == "GET"
    assert args[1].endswith("/dicom-web/studies/study-uid-1/series")


@pytest.mark.asyncio
async def test_get_study_metadata_success(client):
    mock_response = httpx.Response(
        200,
        json=[{"00080018": {"vr": "UI", "Value": ["sop-uid-1"]}}],
    )
    mock_cm, mock_client = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.get("/api/v1/dicom/studies/study-uid-1/metadata")

    assert res.status_code == 200
    assert res.json()[0]["00080018"]["Value"] == ["sop-uid-1"]
    args, _ = mock_client.request.call_args
    assert args[1].endswith("/dicom-web/studies/study-uid-1/metadata")


@pytest.mark.asyncio
async def test_download_instance_file_success(client):
    mock_response = httpx.Response(200, content=b"RAW-DICOM-BYTES")
    mock_cm, _ = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.get("/api/v1/dicom/instances/inst-123/file")

    assert res.status_code == 200
    assert res.headers["content-type"] == "application/dicom"
    assert res.content == b"RAW-DICOM-BYTES"


@pytest.mark.asyncio
async def test_get_instance_preview_success(client):
    mock_response = httpx.Response(200, content=b"\x89PNG\r\n\x1a\n")
    mock_cm, _ = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.get("/api/v1/dicom/instances/inst-123/preview")

    assert res.status_code == 200
    assert res.headers["content-type"] == "image/png"
    assert res.content == b"\x89PNG\r\n\x1a\n"


@pytest.mark.asyncio
async def test_delete_study_success(client):
    mock_response = httpx.Response(200, json={"RemainingAncestor": None})
    mock_cm, mock_client = _mock_orthanc_client(mock_response)

    with patch("app.routers.dicom.httpx.AsyncClient", return_value=mock_cm):
        res = await client.delete("/api/v1/dicom/studies/orthanc-study-1")

    assert res.status_code == 200
    assert res.json() == {"RemainingAncestor": None}
    args, _ = mock_client.request.call_args
    assert args[0] == "DELETE"
    assert args[1].endswith("/studies/orthanc-study-1")
