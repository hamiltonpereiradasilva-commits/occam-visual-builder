# OCCAM Visual Builder para macOS

## Interface RAD/OVCL

Na pasta do projeto, execute `./run.command` para abrir a interface Qt
com paleta de componentes, Designer de formulários e Inspetor de Objetos.
A homologação R7D foi aprovada.

Para ativar os rastros do mouse no Terminal durante a depuração, execute:

```sh
OCCAM_DEBUG_MOUSE=1 ./run.command
```

## Edição Tk anterior

Chamadas de `run.command` com argumentos abrem a edição Tk, conforme
os exemplos abaixo.

Editor e ambiente de projetos OCCAM para macOS Intel x86_64. A GUI Tk utiliza a toolchain INMOS original e exclusivamente o T425-SIM nativo validado nas etapas R2 RESUME e R3.

Na pasta do projeto, abra o exemplo com:

```sh
./run.command examples/hello/project.occam.json
```

Requer o Python 3.14 e Tk já disponíveis neste Mac. Nenhuma instalação adicional é realizada pelo launcher.

Use **Novo projeto** para informar nome lógico, diretório e nome independente do fonte principal. Escolha o template Hello World homologado (`hello`) ou o programa sem saída textual (`empty`), com encerramento HOSTIO. **Abrir projeto** carrega um `project.occam.json`. O editor preserva espaços e indentação; Tab insere dois espaços. **Build** salva o arquivo e executa OC → ILIST → ILINK → OCCONF → ICOLLECT em segundo plano. A primeira compilação pode levar vários minutos. **Run** executa somente a imagem gerada para o conteúdo atual; **Stop** cancela apenas o processo desta execução. **Clean Build** apaga apenas os produtos identificados, preservando fontes, bibliotecas e logs.

O menu **Projeto** seleciona o fonte principal, o PGM e bibliotecas adicionais. O projeto de exemplo usa o Hello validado na R3, `/ta /h`, `compat-v14`, `IBOARDSIZE=#400000` e o PGM histórico, sem introduzir hardware físico. O backend compila um módulo principal, seus includes e bibliotecas.

Os snapshots de entrada, resultados, comandos, hashes e logs integrais ficam em `.ovb/builds/<execução>/` dentro de cada projeto. O console limita o histórico exibido para manter a interface fluida; os logs em disco são completos. Uma alteração, falha de build ou cancelamento invalida a imagem anterior para execução.

O backend pode ser usado sem Tk:

```sh
cd "$HOME/occam-visual-builder"
/usr/local/bin/python3.14 -m toolchain.cli build examples/hello/project.occam.json
/usr/local/bin/python3.14 -m toolchain.cli run examples/hello/project.occam.json
```

O runtime aprovado está em `runtime/t425-sim-macos/build/macos/t425-sim`, SHA256 `f3b90f90a9c0993ff90453ef2c290e9cf3c813b65858ddadac76cb1452d480b9`. A aplicação verifica sua identidade antes de executar cada ferramenta; não recompila o runtime. CORE, VM, CHANNEL, scheduler, PHY, IServer e fontes originais INMOS permanecem preservados. EMUL64 e T414 não são utilizados pelo aplicativo.

Relatórios R4: `~/T425_OUTPUT/VISUAL_OCCAM/VOB_002R4/`. Os experimentos anteriores permanecem em `tests/` e `runtime/` como evidência histórica, separados do aplicativo.


Na revisão R4.1 B, o menu **Arquivo** separa operações de documento e projeto:

- **Novo arquivo** cria um documento no projeto; não troca automaticamente o fonte principal.
- **Salvar como** cria uma cópia do documento, preservando o original. Se o documento for o fonte principal e o destino estiver no projeto, atualiza o manifesto e a referência `#USE` do PGM, sem renomear procedimentos OCCAM. Um destino externo fica identificado como documento externo; Build/Run ficam desabilitados até abrir um documento do projeto.
- **Renomear arquivo** altera o arquivo existente e atualiza as referências pertinentes, com rollback em falha de gravação.
- **Salvar projeto como** cria uma cópia independente dos fontes, configuração e bibliotecas adicionais, sem compartilhar o diretório de build.
- **Renomear projeto** altera somente o nome lógico; o diretório físico permanece no local escolhido.

Os diálogos próprios Tk têm campos editáveis, foco inicial e Enter/Escape. **Salvar/Descartar/Cancelar** protege trocas de contexto e fechamento. Command+N/O/S, Command+Shift+S/N, Command+W/Q chamam os mesmos controladores dos menus. Durante execução, trocas de projeto e gravação ficam bloqueadas; Stop atua somente no processo atual.

O editor lê e grava UTF-8 sem normalizar finais de linha, remover espaços ou acrescentar delimitadores. O exemplo distribuído foi restaurado byte a byte do Hello homologado. O compilador original pode exigir newline após o `:` final; a aplicação preserva o documento e apresenta o diagnóstico, sem corrigir automaticamente fontes arbitrários.

Relatórios da revisão: `~/T425_OUTPUT/VISUAL_OCCAM/VOB_002R4_1/`. A validação manual do usuário permanece necessária; nenhuma aprovação manual é inferida dos testes automatizados.


### Editor visual R5.1

Abra um projeto experimental vazio. No menu **Visual**, use **New Visual Program**
e salve o documento `.occvis.json` no diretório do projeto. Selecione um contêiner
no canvas para inserir filhos pela paleta. **Earlier** e **Later** alteram
explicitamente a ordem em SEQ. Arrastar altera somente a posição gráfica.
Use **Apply** para gravar as propriedades do bloco selecionado.

**Preview Source** mostra o resultado da geração. **Export Source** grava uma
cópia. **Generate Source** atualiza o fonte principal e o ponto de entrada do
projeto após a seleção do arquivo de destino. Em um projeto vinculado, o
documento visual é a origem do fonte gerado. Alterações semânticas exigem
nova geração e compilação antes de **Run**. A aba de texto continua disponível
para projetos textuais e para inspecionar o OCCAM gerado.

O perfil **T425 HOSTIO entry** aplica a assinatura e o encerramento usados
pelo projeto hospedado. Os nomes em **Output INTs as characters** referem-se
a variáveis INT declaradas no PROC de entrada. Cada valor deve caber em BYTE.
