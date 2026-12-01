from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="graph", title="Bilgi grafiği", version="1.4.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Kavramlar, kaynaklı ve model önerili ilişkiler, ön koşul döngüleri, kişisel öğrenme yolu.")
