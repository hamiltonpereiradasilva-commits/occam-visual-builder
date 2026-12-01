# Registro da RAD/OVCL no macOS

## Etapas homologadas

- O launcher abre a interface Qt RAD/OVCL com `./run.command`.
- O redimensionamento pela borda direita passou no Mac.
  `OCCAM_DEBUG_MOUSE=1 ./run.command` habilita os rastros do arraste.
- A homologação R7D cobre os esquemas, as propriedades editáveis, os eventos
  declarados e a restauração dos padrões dos componentes do Transputer.
- O Designer insere T425, T805, T800, Link, TransputerNetwork e C004Switch.
  O Inspetor configura nós e pontas dos links. NetworkDesigner identifica
  conflitos de porta e referências a nós inexistentes.
- O teste da topologia cobre inserção, edição, renomeação com atualização
  das referências, desfazer e refazer, duplicação, gravação e reabertura.

## Evidência no Mac

- `R7D_RESULT=PASS`
- `OVCL_TOPOLOGY_DESIGNER=PASS`

O repositório guarda o código, os recursos visuais e os testes. A execução
em outra máquina requer Python com PySide6. As funções que dependem do
runtime e da toolchain requerem as instalações locais correspondentes.

## Pendências

- Integrar a topologia salva à execução no runtime.
- Alimentar LinkMonitor e CoreDebugger com telemetria real.
- Homologar a conexão física e os eventos do LinkUSB de ponta a ponta.
