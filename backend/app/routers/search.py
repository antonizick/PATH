"""Debug search endpoint: embed a query, retrieve top-k chunks.

Phase 1 acceptance harness — proves the full embed+store+retrieve pipeline.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session

from ..database import get_session
from ..embeddings import EmbeddingError, batch_embed
from ..models import Curriculum, User
from ..security import get_current_user
from ..vectorstore import search as vec_search

log = logging.getLogger("path.search")

router = APIRouter(prefix="/api", tags=["search"])


@router.get("/search")
def search_chunks(
    q: str = Query(..., min_length=1, description="Search query text"),
    curriculum_id: int = Query(..., description="Curriculum to search within"),
    k: int = Query(default=5, ge=1, le=50, description="Number of results"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> dict:
    """Embed query, retrieve top-k chunks from the curriculum's vector corpus.

    Owner-scoped: only searches sources belonging to the authenticated user's curriculum.
    """
    # Verify curriculum ownership
    curr = db.get(Curriculum, curriculum_id)
    if not curr or curr.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")

    # Embed the query
    try:
        vectors = batch_embed([q])
        query_vec = vectors[0]
    except EmbeddingError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Embedding service unavailable: {e}",
        )

    # Retrieve
    results = vec_search(query_vec, curriculum_id=curriculum_id, k=k)

    return {
        "query": q,
        "curriculum_id": curriculum_id,
        "k": k,
        "results": results,
    }
