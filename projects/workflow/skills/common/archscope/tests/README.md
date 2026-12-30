# Tests de archscope

```bash
python3 tests/run_tests.py          # todos los casos
python3 tests/run_tests.py -v       # además, los que pasan y el detalle de los saltados
python3 tests/run_tests.py --only=classify   # filtra por subcadena del nombre
```

Exit 0 = todo verde (los saltados no son fallos). Exit 1 = algún caso falló.

Sin dependencias: biblioteca estándar de Python 3. Los scripts se ejercitan por
su **CLI**, en un directorio temporal por caso, tal y como los invoca
`SKILL.md`; no se importan sus funciones, porque lo que se rompe en la práctica
son los contratos de línea de órdenes y los códigos de salida.

## Qué se salta y por qué

| Dependencia | Casos | Comportamiento |
|---|---|---|
| `sqlglot` (directo o vía `uvx --with sqlglot python`) | los 10 de `classify_sql` | `SKIP`, nunca `FAIL` |
| Chromium / Chrome | el del DOM renderizado | `SKIP`, nunca `FAIL` |
| `git` | los 6 de `freshness` | `SKIP`, nunca `FAIL` |

Los casos de `freshness` construyen un repositorio git de usar y tirar en el
directorio temporal, aislado de la configuración de la máquina
(`core.hooksPath`, plantillas, firma de commits): un hook global que exija pull
request para ramas protegidas no puede hacer fallar la suite.

La suite tiene que seguir siendo útil sin red y en una máquina pelada, así que
una dependencia ausente no puede teñir de rojo lo que sí se pudo comprobar. Lo
que no se puede probar se dice, no se aprueba por defecto — la misma regla que
gobierna `unresolved[]` en el propio grafo.

## La regla

**Cada caso existe porque el defecto fue real, y debe fallar cuando su
corrección se revierte.** Un test que sigue verde tras deshacer el arreglo no
prueba nada; comprobarlo es parte de escribirlo:

```bash
cp -r ~/.claude/skills/archscope /tmp/mut && \
  # deshaz un arreglo en /tmp/mut/... y ejecuta:
  python3 /tmp/mut/tests/run_tests.py
```

Los 9 arreglos de la v1.2 y las 6 comprobaciones de la v1.3 están verificados
así: revertir cualquiera de ellos hace fallar su caso. La ronda de la v1.3
encontró un hueco real por este método — ningún caso cubría la rama de cambios
ya commiteados de `freshness --check`, y el mutante sobrevivió hasta que se
añadió. Cuando corrijas algo en esta skill, el caso entra en el
mismo cambio.

## Fixtures

Solo cinco ficheros en `fixtures/`, porque las variantes se derivan en memoria
durante la ejecución (FK colgante, arista duplicada, colisión de slug,
`</script>` inyectado). Así el grafo tiene **una sola fuente de verdad** y las
variantes no divergen cuando se toca el fixture base.

| Fichero | Qué aporta |
|---|---|
| `architecture.valid.json` | 7 nodos en 5 lanes, 2 flujos (uno con `branch`), una FK, un hueco `dynamic-sql`, dos escritores sobre `public.orders` — uno aplicación y otro paquete, con `ops` — y ningún flujo `webhook`, para comprobar que ese WARNING informa sin bloquear |
| `routines.postgres.json` | CTE, `INSERT`/`UPDATE`/`DELETE`, `Orders` frente a `orders`, un cuerpo que no parsea, un cuerpo vacío, `CALL` resuelto y `CALL` fantasma |
| `routines.tsql.json` | `EXEC` entre procedimientos y `dbo.clients` frente a `DBO.CLIENTS` |
| `routines.ops.json` | las cuatro operaciones de escritura: `INSERT` y `DELETE` sobre la misma tabla, `UPDATE`, `TRUNCATE`, más una lectura |
| `routines.plsql.json` | diez construcciones PL/SQL reales (package body, bloque anónimo, cursor, `EXECUTE IMMEDIATE`, `MERGE`, `EXCEPTION`, trigger, `BULK COLLECT`, función, llamada entre paquetes). No fija cuántas entiende sqlglot —eso cambia con las versiones— sino que **ninguna quede en silencio** |

Si tocas `architecture.valid.json`, revisa las constantes de
`t_validate_fix_stats` (resueltos, dinámicos y porcentaje) y los recuentos de
`t_viewer_dom`: son afirmaciones exactas sobre ese grafo, a propósito.
