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

## Compilar e executar projetos OCCAM

Na RAD/OVCL, abra um arquivo `project.occam.json` pelo menu **Execução OCCAM**.
Use **Build**, **Run** e **Stop** para compilar, executar a imagem validada e
cancelar a operação. O painel **Build / Output** mostra a saída e os relatórios.

O controlador usa a configuração `.pgm` do projeto e o runtime aprovado
da instalação local. Formulários que contêm topologia Transputer ainda não
podem ser compilados ou executados por esse fluxo.

### Validação nativa no Mac

Com a instalação operacional em `~/occam-visual-builder`, rode
`./tools/validate_occam_macos.command` a partir do checkout Git.
O script usa uma cópia isolada do Hello em `~/Downloads`, verifica a
identidade do runtime e a integridade da toolchain e executa Build e Run
pela própria RAD/OVCL.

Em 1 de dezembro de 2026, o commit `98681dc` passou no Mac. O Build
concluiu OC, ILIST, ILINK, OCCONF e ICOLLECT. O Run exibiu
`Hello world...` e terminou com código 0, `cpu_error=0` e
`iserver_status=0`. O resultado foi `OVCL_OCCAM_NATIVE=PASS`.

Para validar Stop num processo real, execute
`./tools/validate_occam_macos.command --stop-only`. O teste solicita
o cancelamento após o início de OC e verifica o encerramento do processo
e o resultado `CANCELLED`. Em 1 de dezembro de 2026, o teste do commit
`12a5fcf` confirmou o cancelamento de OC no Mac com
`OVCL_OCCAM_NATIVE_STOP=PASS`.

Para testar outra instalação ou outro projeto, passe a pasta da instalação
e o caminho do arquivo `project.occam.json` como argumentos.

## LinkMonitor

Ao concluir Run com sucesso, o LinkMonitor mostra os totais de transmissão
e confirmação informados pelo T425-SIM. Os valores são da execução inteira.
O T425-SIM standalone não informa recepção ou contadores por porta. Os valores
são limpos ao abrir outro projeto ou iniciar outra execução. O teste
nativo compara a tabela com o resumo final do simulador. Em 1 de dezembro
de 2026, o commit `747eec9` passou no Mac com
`OVCL_LINKMONITOR_NATIVE=PASS (TX=32, ACK=32)`.

## Rede física e virtual

O Inspetor salva `NetworkMode` em `TransputerNetwork`. Use `VIRTUAL`
para planejar uma rede emulada e `PHYSICAL` para uma rede de hardware.
Formulários anteriores abrem com `VIRTUAL`.

Para projetos OCCAM já configurados, o seletor da barra de ferramentas
oferece **Virtual — T425-SIM** e **Físico — LinkUSB**. Build continua
usando a toolchain emulada nos dois modos. Run físico pede o backend
`USB_VENDOR` e só registra sucesso quando o adapter informa tráfego
bidirecional.

No alvo físico, adicione um **LinkMonitor** com `NodeID` vazio e
`LinkIndex=0` para acompanhar a conexão de boot do host. O monitor
mostra os bytes enviados e recebidos durante o Run e conserva os
totais ao final. O backend fornece um único fluxo de telemetria para
essa conexão. O campo ACK e os monitores associados a outros nós ou
portas ficam sem valores.

Com o adaptador conectado ao transputer de destino, rode
`./tools/validate_occam_macos.command --physical` em um clone Git.
O script compila e executa o Hello pela RAD/OVCL, compara os contadores
do monitor com `linkusb.json` e salva os relatórios em `~/Downloads`.
O teste com hardware passa quando aparece `OVCL_LINKUSB_PHYSICAL=PASS`.

Para a placa **LINKUSB Bulk** (`1209:4250`), selecione
**Físico — LinkUSB Bulk** ou rode o validador com `--physical-bulk`.
Esse caminho usa o Link0 para o boot e atende as operações HOSTIO
de console e encerramento necessárias ao Hello. O LinkMonitor conta
bytes na interface USB. O Run Bulk mantém RESET inativo e exige o
relatório B4 para confirmar o ACK físico do primeiro byte e de cada
bloco antes de avançar. Na porta Link1, ele envia um byte por vez.

No Mac, o executor de linha de comando do commit `55bde8b` carregou
3.267 bytes do Hello de INMOS pelo Link0, recebeu `Hello world...` e
terminou com `LINKUSB_BULK=PASS (exit with 0)`. O teste
`--physical-bulk` verifica também o Run pela RAD/OVCL e o LinkMonitor.
No commit `ff4a502`, o teste `--physical-bulk-run-only` passou no Mac
reutilizando o Build. A RAD/OVCL executou o Hello pelo Link0 e
confirmou `OVCL_LINKUSB_PHYSICAL_MONITOR=PASS (TX=3275, RX=32)` e
`OVCL_LINKUSB_PHYSICAL=PASS`.

O runtime atual executa um core T425 na via virtual. A inicialização
de vários cores a partir de um formulário e a execução de modelos T800
e T805 dependem dos respectivos backends.

### Ligações da rede virtual

Em **OVCL → Exportar ligações da VM T425**, exporte a rede virtual como
`.t425vm`. O arquivo representa nós e conexões, com IDs administrativos
de 0 a 200. O nó selecionado em `BootNode` recebe o ID 0. Seu Link0 é
reservado ao host. Parâmetros como frequência, memória e imagens de boot
continuam registrados no formulário.

O carregador em `runtime/t425-vm/ovcl_topology.c` recebe os cores T425
inicializados pelo chamador e monta a topologia pela API nativa da VM.
O executável homologado ainda usa sua inicialização de um único nó.
O teste `runtime/t425-vm/test_ovcl_topology.c` usa a implementação
`t425_vm_topology.c` da distribuição do T425-SIM e um manifesto de dois
nós com a conexão `link 0 1 1 2`.

### Executor de rede virtual

`./tools/validate_virtual_network.command` compila um executor separado
usando a base de fontes local do T425-SIM e testa dois cores. Cada core
carrega uma imagem de instruções em RAM e executa pelo agendador nativo.
O teste confirma que a primeira instrução de cada imagem deixa um
valor distinto em Areg. O commit `b98aa10` passou no Mac com
`OVCL_VM_TWO_CORES=PASS`. O relatório inclui IPtr, Wdesc, Areg, Breg e Creg.

O executor recebe uma topologia `.t425vm`, um número de rodadas e uma
imagem binária de RAM por nó, em ordem de ID. Para executar uma rede pelo
**Run** da RAD/OVCL, selecione **Virtual — T425-SIM**, informe a imagem
de RAM em `BootSource` de cada T425 e selecione o binário `ovcl-t425-vm`
gerado pelo script. Caminhos relativos são resolvidos pela pasta do
formulário salvo. A saída aparece em **Build / Output** e em
`~/Downloads/occam-rede-*/execucao.log`. **Stop** encerra o processo
da rede. O teste pela interface emite `OVCL_VIRTUAL_RUN=PASS`.

### Boot inicial pelo link

O nó definido em `BootNode` também aceita um arquivo `.boot` em
`BootSource`. O arquivo contém um byte de tamanho (2 a 255), seguido
por essa quantidade de bytes de código e, opcionalmente, dados adicionais. O executor envia o
bloco pelo Link0 reservado ao host e deixa a rotina de bootstrap do
T425 carregar e iniciar o programa. Os demais nós recebem imagens de
RAM. O teste `OVCL_VIRTUAL_ROOT_BOOT=PASS` inicia esse fluxo pelo
botão Run e confirma que o nó de destino recebeu `0x5A`. O commit
`4ac9b55` passou nesse teste no Mac.

Após o primeiro bloco, o executor entrega os bytes restantes pelo
Link0, um por vez, conforme o programa os consome. O nó raiz tem o
mesmo mapa de 4 MiB de RAM do T425-SIM standalone. O teste
`OVCL_VM_EXTERNAL_RAM_STREAM=PASS` confirma que o programa recebeu
os bytes adicionais em RAM externa e os leu na ordem correta.
Também verifica que a execução acusa erro se terminar com bytes
pendentes no link.

### HOSTIO da rede virtual

Para executar uma imagem INMOS pela RAD/OVCL, indique o arquivo
`.btl` em `BootSource` do nó definido por `BootNode` e acione **Run**
no alvo virtual. Os demais nós podem usar imagens de RAM ou iniciar
por um link conectado. A saída HOSTIO
aparece em **Build / Output** e no relatório de execução.

O executor oferece o modo `--hostio`. Após o fluxo
de boot, o Link0 atende um subconjunto do protocolo do IServer
para saída no console, flush, linha de comando vazia e encerramento.
O teste `OVCL_VM_HOSTIO_PROTOCOL=PASS` roda instruções T425 com
`SP.WRITE` e `SP.EXIT`. O teste da imagem Hello compilada pela
toolchain INMOS usa `OCCAM_HOSTIO_BTL` com o caminho da imagem
`hello-new.btl` e emite `OVCL_VM_HELLO_BTL=PASS` quando o Hello
escreve no console e encerra pelo protocolo.

No Mac, o commit `3b760f8` executou o Hello real pela linha de
comando com `OVCL_VM_HELLO_BTL=PASS`. A etapa adicional
`OVCL_GUI_HELLO_BTL=PASS` também passou no Mac pelo botão Run,
no commit `e5fbb7b`.

### Boot distribuído

Configure `BootMode=LINK` em um nó T425 secundário para que ele
espere código em uma porta conectada. O nó raiz continua usando
`BootMode=IMAGE` e precisa executar um programa que envie o bloco
de bootstrap pelo link da rede. Quando o nó secundário recebe o
bloco, a rotina de bootstrap do próprio T425 carrega e inicia
o código recebido.

O teste `OVCL_GUI_DISTRIBUTED_BOOT=PASS` inicia o nó raiz pelo Link0.
O programa raiz envia 96 bytes de código ao nó secundário, que
inicia pelo Link2 e depois recebe e lê o byte de aplicação `0x5A`.
O teste confere a execução pelo Run e os contadores nas duas pontas.
O commit `cf8d129` passou nesse teste no Mac. Cada nó que inicia
por link tem 4 MiB de RAM total, incluindo a RAM interna.

### Build e Run de um projeto distribuído

O exemplo `examples/distributed` inclui o projeto OCCAM, a configuração
INMOS e o formulário RAD/OVCL. O `network.pgm` e o formulário ligam
o Link1 do T425 raiz ao Link2 do secundário. O Link0 da raiz é reservado
ao host.

O projeto usa `additional_entry_procedures` para gerar uma unidade
ligada por procedimento. O ILINK escolhe `network` como entrada de
`network.cah` e `worker` como entrada de `worker.cah`. O OCCONF usa
as duas unidades para configurar os processadores.

No formulário, `BootMode=PROJECT` na raiz usa a última imagem
verificada do projeto aberto. Depois de alterar os fontes ou a
configuração, use **Build** para gerar uma nova imagem. Com
`BootMode=LINK`, o secundário espera o código pelo enlace indicado
na configuração da rede.

Para validar no Mac, execute `./tools/validate_occam_macos.command --distributed`
em um clone Git. O script abre o formulário, aciona **Build**, executa
a imagem gerada pelo ICOLLECT com **Run** e grava os relatórios em
`~/Downloads`. O marcador `OVCL_INMOS_DISTRIBUTED=PASS` exige que
o secundário inicie pelo Link2, responda 91 ao receber 90, e que a
raiz imprima a resposta e encerre pelo HOSTIO. A homologação com a
toolchain INMOS passou de OC a ICOLLECT no Mac no commit `2e7994d`.
No commit `97ae5e2`, a mesma imagem `network-new.btl` passou pelo
botão **Run** da RAD/OVCL no Linux e pelo executor da VM no Mac.
O teste no Mac registrou `OVCL_VM_INMOS_DISTRIBUTED=PASS` em
61.964 rodadas, com boot do segundo nó pelo Link2, resposta
`90 -> 91` e encerramento HOSTIO com código 0. No commit `8c89dcb`,
o script `--distributed` também concluiu **Build → Run** pela RAD/OVCL
no Mac em uma única execução, usando a imagem recém-gerada pelo ICOLLECT.
O resultado foi `OVCL_INMOS_DISTRIBUTED=PASS`.

Para repetir a execução sem recompilar com INMOS, use
`OCCAM_DISTRIBUTED_BTL=/caminho/network-new.btl ./tools/validate_virtual_network.command`.

### Transporte entre nós

O mesmo script testa o tráfego nativo nas duas direções em
`Node0:Link1 ↔ Node1:Link2`. Ele verifica a porta de destino, a
retirada de cada byte uma única vez e a recusa de um novo byte
enquanto o anterior aguarda leitura. O marcador é
`OVCL_VM_TRANSPORT=PASS`. O teste aciona a PHY diretamente.

O executor também atende transmissões DMA ativas por core. O teste
`OVCL_VM_DMA_TX=PASS` cria pedidos simultâneos nas duas pontas, segura
um pedido enquanto a porta de destino está ocupada e verifica que ambos
os bytes chegam uma vez. O teste prepara os pedidos DMA pela API do
core. O commit `90e4f63` passou no Mac com
`OVCL_VM_DMA_TX=PASS` e `OVCL_VM_TRANSPORT=PASS`.

O teste `OVCL_VM_PROGRAM_LINK=PASS` executa dois programas de RAM
com instruções T425. O nó 0 envia `0x5A` com `OUT` no Link1 e
registra `0x2A` em Areg para confirmar a retomada. O nó 1 recebe
pelo Link2 com `IN` e lê o byte de sua memória com `LB`.
O executor inicializa o adaptador de recepção por core e sinaliza
a conclusão do DMA de saída ao escalonador. O commit `d2dd31c`
passou no Mac com `OVCL_VM_PROGRAM_LINK=PASS`.

## CoreDebugger

Insira um **CoreDebugger** no Designer e preencha `NodeID` no Inspetor
para acompanhar um nó específico. Se o campo ficar vazio, o painel
mostra o nó definido em `BootNode`. Ao concluir Run com sucesso, o
painel mostra os valores finais de IPtr, Wdesc, Areg, Breg, Creg, MPC
e os 118 bits da MIR. Os valores também constam no relatório da VM.

Use **Depuração VM → Iniciar pausado…** para iniciar na rodada zero.
**Avançar 1 rodada** move cada core uma vez pelo agendador. Uma rodada
pode corresponder a parte de uma instrução. **Continuar** executa lotes
de até 128 rodadas. **Pausar** para no próximo limite de lote.
Os painéis atualizam os registradores em cada parada. O número de
rodadas escolhido ao iniciar é o limite da sessão. **Stop** encerra
a VM.

O teste automatizado emite `OVCL_VM_DEBUG=PASS` após conferir início
pausado, avanço, pausa após continuar e conclusão. O commit
`5985bd8` passou no Mac.

Enquanto a VM está pausada, **Definir ponto de parada…** permite
selecionar um nó e um endereço hexadecimal de 32 bits. Cada nó tem
um ponto ativo por sessão. Ao continuar, a VM pausa antes de buscar
uma instrução nesse endereço. **Remover ponto de parada…** limpa
o ponto do nó selecionado.

**Ler memória…** mostra no painel **Build / Output** de 1 a 256 bytes
consecutivos a partir de um endereço no nó escolhido. Regiões
indisponíveis são informadas e a VM permanece pausada. Os testes
emitem `OVCL_VM_BREAKPOINT=PASS` e `OVCL_VM_MEMORY_READ=PASS`.

### Contadores da rede virtual

Em uma execução da rede virtual, configure `NodeID` e `LinkIndex`
(0 a 3) no Inspetor do LinkMonitor. Com `NodeID` vazio, o painel
usa o nó de boot. As portas conectadas exibem os bytes enviados,
recebidos e confirmados pelo transporte virtual ao final do Run.
Uma transmissão é confirmada quando entra na fila do destino. A
recepção só conta quando o core retira o byte dessa fila.
Portas desconectadas e o Link0 reservado ao host ficam sem contadores.

O teste `OVCL_LINKMONITOR_PORTS=PASS` confere os dois painéis usando
a transmissão do Link1 do nó raiz para o Link2 do segundo nó.

## PGM HOSTIO gerado pelo Designer

Abra ou crie um projeto OCCAM, insira um T425 e uma TransputerNetwork
e informe um novo caminho relativo `.pgm` em `ConfigurationFile`.
Use **Gerar PGM da topologia** para gerar a configuração HOSTIO e
selecioná-la no projeto. **Aplicar PGM da topologia ao projeto**
seleciona um arquivo existente. Use **Build** para salvar o fonte e
compilar com a configuração selecionada. Com o PGM HOSTIO da topologia
de um nó, **Run** no alvo virtual usa o T425-SIM.

No Mac com a instalação homologada, execute
`./tools/validate_occam_macos.command --generated-pgm`. A verificação
confirma que o OCCONF usou o PGM gerado e que a imagem recém-compilada
imprimiu `Hello world...`. Os marcadores esperados são
`OVCL_PGM_OCCONF=PASS` e `OVCL_PGM_HELLO=PASS`. Os dois passaram no Mac no commit
`79f5aad`.

## Portas físicas e eventos LinkUSB Bulk

Selecione **Físico — LinkUSB Bulk** e escolha **Execução OCCAM →
Porta LinkUSB Bulk → Link0/Link1**. Conecte o alvo na porta escolhida
antes do Run com TX e RX cruzados e GND comum. A polarização é
interna aos GPIOs, sem fio de RESET ou resistores externos. A seleção
inicial é Link0. O backend legado mantém a configuração anterior.

Configure `LinkIndex` como 0 ou 1 no LinkMonitor e deixe `NodeID` vazio.
A porta usada no Run mostra os bytes Bulk enviados e recebidos. Com
firmware F271/B4, o adaptador também fornece o total de ACKs físicos
recebidos e os contadores USB da outra porta. Os valores B4 são
diferenças a partir da leitura anterior ao boot e aparecem após o
boot e ao final da execução. Uma amostra indisponível aparece como **—**.

O componente LinkUSB mostra status e bytes no Inspetor. O backend
registra `OnConnect` após abrir a interface, `OnReceive` para cada
transferência Bulk IN com bytes, `OnError` em falha e `OnDisconnect`
ao liberar a interface. A OVCL exibe os eventos em **Build / Output**
e emite o sinal Qt `link_event` em cada componente LinkUSB habilitado.
O evento inclui o nome do procedimento configurado, quando houver.
Esse nome é metadado do evento. A execução OCCAM segue o programa
compilado e o protocolo HOSTIO.

Com o transputer conectado ao Link0 no Mac, execute
`./tools/validate_occam_macos.command --physical-bulk`. Para testar
o Link1, conecte o transputer nessa porta e execute a variante
`--physical-bulk-link1`. O teste espera `OVCL_LINKUSB_PHYSICAL=PASS`
e `OVCL_LINKUSB_EVENTS=PASS`. `OVCL_LINKUSB_NO_RESET=PASS` confirma
que o Run pulou o RESET e recebeu ACK pelo boot completo.
`OVCL_LINKUSB_B4_PORTS=PASS` confirma
contadores nas duas portas. `OVCL_LINKUSB_B4_PORTS=UNAVAILABLE` indica
que o firmware não forneceu todas as leituras esperadas. O relatório
da execução inclui `logs/linkusb.json` e `logs/linkusb.events.jsonl`.
