from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.core.rbac import AdminUser, DbSession
from app.schemas import LicenseOut, LicenseUpdate
from app.services import license as license_service
from app.services.license import LicenseError

router = APIRouter()


@router.get("/license", response_model=LicenseOut)
async def get_license(admin: AdminUser, db: DbSession) -> LicenseOut:
    row = await license_service.current(db)
    if row is None:
        return LicenseOut()
    return LicenseOut(
        company=row.company,
        expires_at=row.expires_at,
        seats=row.seats,
        features=row.features or {},
        verified=row.verified,
        verified_at=row.verified_at,
    )


@router.put("/license", response_model=LicenseOut)
async def put_license(body: LicenseUpdate, admin: AdminUser, db: DbSession) -> LicenseOut:
    try:
        row = await license_service.store(db, body.license_file)
    except LicenseError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_license", "message": str(exc)},
        ) from exc
    if not row.verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "bad_signature",
                "message": "The license signature does not match this instance's public key.",
            },
        )
    return LicenseOut(
        company=row.company,
        expires_at=row.expires_at,
        seats=row.seats,
        features=row.features or {},
        verified=row.verified,
        verified_at=row.verified_at,
    )
