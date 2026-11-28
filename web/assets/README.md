# Body-kun no visor low poly

As duas malhas de exibição vêm dos GLBs salvos da biblioteca Body-kun do PREVIS-DIRECTOR. Cada arquivo reúne 6.900 triângulos da anatomia correspondente, o esqueleto de 63 ossos, as matrizes de ligação e os pesos dos vértices mantidos. A redução de faces usa o Meshopt Simplifier distribuído com Three.js e considera posição, normal e atributos de rig.

| Arquivo no visor | Origem em `PREVIS-DIRECTOR/character_library` | SHA-256 da origem |
| --- | --- | --- |
| `body-kun-male.glb` | `male/BK02_azul.glb` | `45d8ee2137f64b4fbd0557cdc106c3f12b3e6a708a1a1d2d26f596191cab5a98` |
| `body-kun-female.glb` | `female/BK02_azul.glb` | `514a5b1c0c7511a8a6f538578f07a91a255e3a4e0fdc4bfc31a38c4862e28bae` |

O visor carrega o GLB no navegador. O piloto usa o rig para assentar no selim, apoiar os pés e fechar os dedos no guidão. Capacete e proteções são acessórios facetados presos aos ossos. Os personagens de pé reutilizam as mesmas duas anatomias.
