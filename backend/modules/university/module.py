from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="university", title="Üniversite", version="1.1.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    description="Akademik kayıt, not/GNO simülasyonu, mezuniyet planlayıcı, transkript içe aktarma, sınav çalışma planı.")
