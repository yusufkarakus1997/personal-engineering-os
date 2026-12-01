from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS

MODULE = ModuleSpec(
    name="mathlab", title="Matematik ve mühendislik laboratuvarı", version="1.2.0", migrations=MIGRATIONS, entities=ENTITIES,
    router=router, description="Güvenli ifade ayrıştırıcı, SymPy/SciPy ile doğrulamalı hesap, kontrol sistemleri, mühendislik hesapları.")
