# Integração R4

`app/main.py` e `app/window.py` implementam a primeira GUI do projeto, nas pastas já existentes. Não havia aplicação ou framework anterior para substituir. Tk 9.1 do Python 3.14 instalado evita uma nova dependência. `editor/occam.py` implementa texto sem formatação automática, realce, gutter e identificação de alterações.

`project/model.py` gerencia o formato JSON versão 1, arquivos relativos ao projeto, bibliotecas e a identidade por conteúdo. `.ovb/` é reservado ao controle e aos builds. O formato registra nome, alvo T425, fonte principal, PGM, ordem das bibliotecas e caminhos das bibliotecas adicionais. Salvar como copia os fontes e a configuração, sem transportar um build antigo.

`toolchain/controller.py` depende apenas da biblioteca padrão Python e do modelo de projeto. A GUI e a CLI usam a mesma API `build`, `run`, `stop`, `clean`, `wait`, `events`. Uma thread controla subprocessos; duas threads drenam stdout/stderr para logs e para uma fila de eventos. O Tk consome a fila com `after`, sem receber chamadas de widgets das threads de trabalho. O progresso mostra etapa e tempo real, sem percentuais.

Cada operação adquire um `flock` exclusivo do projeto, cria um diretório único, identifica as entradas e verifica o SHA do runtime. A receita e os limites são os da R3. O sucesso exige encerramento natural, código zero, indicadores nativos observados e produtos novos não vazios; ILIST deve reconhecer um objeto LINKABLE OCCAM. Os dados de sucesso são derivados do processo e dos arquivos, nunca preenchidos como constantes.

Estados: IDLE, BUILDING, BUILD_SUCCESS, BUILD_FAILED, RUNNING, RUN_SUCCESS, RUN_FAILED e CANCELLED. Um novo build remove a autorização de executar a imagem anterior antes de lançar qualquer processo. Run confere conteúdo dos fontes, PGM, bibliotecas, projeto, runtime e BTL. O buffer não salvo também bloqueia Run na GUI. Alterações durante o build impedem publicar seu resultado como imagem atual.

Stop sinaliza somente a instância `Popen` pertencente ao controlador. O worker usa TERM e, após três segundos, KILL se necessário. Não usa busca por nome, killall, containers ou grupos de processos externos. Cancelamento, timeout e falha são campos distintos nos registros.

Clean toma o mesmo lock e remove apenas caminhos registrados como produtos de uma etapa, dentro do build do projeto, com hash ainda correspondente. Não usa remoção recursiva. Arquivos desconhecidos, produtos modificados, logs, snapshots de fonte e bibliotecas permanecem preservados. A imagem é invalidada mesmo após Clean.

Os arquivos de `toolchain/inmos/` são cópias verificadas das entradas da R3, com manifesto próprio; não são resultados pré-compilados do Hello. Os únicos BTLs ali são ferramentas INMOS originais. A aplicação nunca copia um Hello BTL para simular compilação.
