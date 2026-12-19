# pytuneslib: convenciones

Librería Python sin dependencias pesadas que lee y escribe bibliotecas de iTunes (`.itl` y XML).
Formato binario: `docs/FORMAT.md` y `docs/KNOWLEDGE.md`.

- Nunca escribir en una biblioteca real: trabajar siempre sobre copias. `samples/` y `out/` están ignoradas por git.
- `ItlDocument` conserva byte a byte lo que no se edita; todo cambio lleva un test que lo compruebe.
- Código, comentarios y documentación del paquete en inglés; compatible con Python 3.10.
- Tests: `python -m pytest -q`. Los que usan una muestra real se saltan si falta `samples/iTunes Library.itl`.
- Finales de línea LF. Los cambios públicos se anotan en `CHANGELOG.md`.
