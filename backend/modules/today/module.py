from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="today", title="Bugün ve günlük görevler", version="2.0.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Gerekçeli günlük öneriler, görev durumları, günlük/haftalık/aylık raporlar, bildirimler.")
