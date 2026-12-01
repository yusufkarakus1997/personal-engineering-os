from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="mentor", title="Mühendislik mentoru", version="1.6.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Asistan, mentor, sınav ve mühendislik görevi modları; rubrik değerlendirme; mülakat; salt okunur kod analizi.")
