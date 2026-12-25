# Perú EPG

Guía electrónica de programación (EPG) consolidada para los servicios DirecTV Perú, Movistar de Perú, Colombia, Chile y Argentina.

## Salida

- `epg.xml`: guía en formato XMLTV.
- `epg.xml.gz`: versión comprimida para reproductores IPTV.

## Funcionamiento

El proyecto recopila la programación disponible de cada servicio, conserva identificadores diferenciados por país y normaliza las marcas de tiempo para representar correctamente los instantes de emisión. La validación detecta registros duplicados, solapamientos y errores de consulta.

La guía se actualizará automáticamente y se publicará desde una rama dedicada.

## Estado

Proyecto en implementación y validación. La disponibilidad y cobertura de la programación dependen de las fuentes de origen.
