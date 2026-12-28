from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.services.vision_detection_handoff import vision_detection_handoff

router = APIRouter()


class DetectionEventRequest(BaseModel):
    category: Optional[Literal["human", "obstacle"]] = Field(
        ...,
        description="'human', 'obstacle', or null when no object is detected",
    )
    source: str = Field(default="webcam", min_length=1, max_length=80)


@router.post("/detection")
async def receive_detection(event: DetectionEventRequest):
    """Receive the latest camera category. This endpoint does not command the robot."""
    return vision_detection_handoff.record(event.category, event.source)


@router.get("/detection")
async def get_latest_detection():
    """Return the latest category received from the detector, or null if none yet."""
    return {"latest": vision_detection_handoff.latest()}
