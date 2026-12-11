"""Private Nix USB metadata discovery."""

from fastapi import APIRouter, HTTPException, Response

from .nix_usb import NixDiscoveryUnavailable, nix_usb_status


def nix_router(*, public: bool) -> APIRouter:
    router = APIRouter(prefix="/api/nix")

    @router.get("/devices")
    def devices(response: Response):
        if public:
            raise HTTPException(403, "Nix USB discovery is disabled on public sites")
        try:
            status = nix_usb_status()
        except NixDiscoveryUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        response.headers["Cache-Control"] = "no-store"
        return status

    return router
