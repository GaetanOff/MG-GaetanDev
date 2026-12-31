"""durées de deux trajets, bornées par des relevés faux

Un relevé faux vaut 64 ou 128 fois le vrai kilométrage. Deux d'entre eux, relevés en décembre 2026,
prouvent qu'un trajet était déjà fini et qu'un autre n'avait pas commencé. Leurs dates sont écrites
ici, car la base ne les a pas tous gardés. Le retour en arrière garde ces horaires.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_instant = sa.DateTime(timezone=True)
_trips = sa.table(
    "trips",
    sa.column("started_at", _instant),
    sa.column("ended_at", _instant),
    sa.column("start_odometer_km", sa.Double),
    sa.column("end_odometer_km", sa.Double),
)

# 106 432 km = 64 x 1 663 : déjà arrivée.
_ARRIVED_AT = datetime(2026, 12, 24, 12, 59, 4, tzinfo=UTC)
# 265 600 km = 128 x 2 075 : pas encore partie.
_STILL_AT = datetime(2026, 12, 28, 9, 59, 47, tzinfo=UTC)


def upgrade() -> None:
    db = op.get_bind()
    shortened = (
        db.execute(_between(1661, 1663, _ARRIVED_AT).values(ended_at=_ARRIVED_AT)).rowcount
        + db.execute(_between(2075, 2093, _STILL_AT).values(started_at=_STILL_AT)).rowcount
    )
    if shortened:
        print(f"Durées corrigées : {shortened} trajets.")


def downgrade() -> None:
    pass


def _between(from_km: float, to_km: float, at: datetime) -> sa.Update:
    """Ce trajet-là, s'il entoure encore cette date."""
    return sa.update(_trips).where(
        _trips.c.start_odometer_km == from_km,
        _trips.c.end_odometer_km == to_km,
        _trips.c.started_at < at,
        _trips.c.ended_at > at,
    )
