// The page in Portuguese (as written) or English. The Portuguese text is the key:
// t("histórico") is "histórico" in Portuguese and "history" in English, and a text
// without a translation stays Portuguese. {name} in a text is filled from vars.
//
// Components call useT() (not just t) so they show the new language at once;
// helpers called while rendering (format.ts, exports.ts) use t and locale().
// Server messages and category names (kept in Portuguese in the data) are
// translated when shown, never when stored.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Lang = "pt" | "en";
const KEY = "talao.lang";
let current: Lang = "pt";

const EN: Record<string, string> = {
  // header and views
  "ler": "read", "histórico": "history", "despesas": "spending", "lote": "batch", "definições": "settings",
  "talão, início": "talão, home", "Vistas": "Views", "Língua": "Language", "Abrir o menu": "Open the menu", "Fechar o menu": "Close the menu", "o lote continua a ler": "the batch keeps reading",
  "Desligar o som da impressora": "Turn the printer sound off", "Ligar o som da impressora": "Turn the printer sound on",
  "som": "sound", "artigos": "items", "sair": "sign out",
  "Conta": "Account", "Fecho de caixa": "Closing the till", "operador": "operator",
  "sair da conta": "sign out", "a sair…": "signing out…",
  "Ler também os artigos e dar-lhes uma categoria (+5–10 s)": "Also read the items and give each a category (+5–10 s)",
  // the model
  "app desligada": "app is off", "sem ligação": "offline", "PC desligado": "PC is off", "a carregar {name}…": "loading {name}…",
  "modelo desconhecido": "unknown model", "servidor parado": "server stopped", "Escolhe um modelo para o arrancar": "Pick a model to start it",
  "Modelo": "Model", "a servir": "serving", "em falta": "missing",
  "trocar fecha o llama-server e arranca o escolhido (~1 min)": "switching closes llama-server and starts the chosen one (~1 min)",
  "só o computador que corre a app pode trocar de modelo": "only the computer running the app can switch models",
  "o modelo troca-se no computador que o corre (app local, porta 8790)": "the model is switched on the computer that runs it (local app, port 8790)",
  "em produção · o mais fiável nos campos": "in production · the most reliable on fields",
  "lê melhor os artigos · às vezes calcula IVA não impresso": "reads items better · sometimes computes VAT that is not printed",
  "melhor no holdout · artigos mais fracos": "best on the holdout · weaker on items",
  "experiência · treinado do modelo base": "experiment · trained from the base model",
  "experiência · séries de fatura corrigidas": "experiment · corrected invoice series",
  "a carregar {name}… pode levar um minuto": "loading {name}… it may take a minute", "{name} pronto": "{name} ready",
  "Não consegui trocar de modelo.": "Couldn't switch models.",
  // notices
  "A app não está a responder.": "The app is not responding.", "Arranca-a noutra janela com": "Start it in another window with",
  "ou com": "or with", ", que arranca também esta página. A página volta sozinha.": ", which also starts this page. The page comes back by itself.",
  "Sem ligação ao site.": "No connection to the site.", "Verifica a internet; a página volta sozinha.": "Check the internet; the page comes back by itself.",
  "O computador com o modelo está desligado.": "The computer with the model is off.",
  "Sem ligação. Verifica a internet e tenta outra vez.": "No connection. Check the internet and try again.",
  "Fechar a mensagem": "Close the message",
  "O histórico e as despesas funcionam; para ler faturas, liga-o e corre": "History and spending still work; to read invoices, switch it on and run",
  // the history (shared)
  "Não guardei no histórico: {error}": "Not saved to the history: {error}", "Não guardei no histórico.": "Not saved to the history.",
  "Não consegui apagar.": "Couldn't delete it.",
  "1 fatura do arquivo antigo passou para o histórico": "1 invoice from the old archive moved to the history",
  "{n} faturas do arquivo antigo passaram para o histórico": "{n} invoices from the old archive moved to the history",
  // the empty page
  "Faturas e talões,": "Invoices and receipts,", "lidos por ti.": "read for you.",
  "Uma foto chega: a app devolve a empresa, o NIF, a data, o número, o total, o IVA e os artigos com categoria. Corriges o que quiseres e levas tudo em JSON ou CSV.":
    "One photo is enough: you get the seller, the tax ID, the date, the number, the total, the VAT and the items, each with a category. Fix whatever you want and take it all as JSON or CSV.",
  "lido neste computador · nada sai daqui": "read on this computer · nothing leaves it",
  "lido no teu computador · guardado na tua conta": "read on your computer · kept in your account",
  "Escolher a foto de uma fatura": "Choose an invoice photo", "Larga a fatura aqui": "Drop the invoice here",
  "Fotografa a fatura": "Photograph the invoice", "ou": "or", "escolhe uma foto": "choose a photo", "cola com Ctrl+V": "paste with Ctrl+V",
  "câmara": "camera", "galeria": "gallery", "A converter a foto HEIC…": "Converting the HEIC photo…",
"Não consegui abrir esta foto HEIC. Tira outra, ou guarda-a como JPG.": "Could not open this HEIC photo. Take another, or save it as JPG.",
"não consegui abrir esta foto HEIC": "could not open this HEIC photo", "da galeria": "from the gallery",
"Fotografar uma fatura": "Photograph an invoice", "Ler outra fatura: fotografar": "Read another invoice: take the photo",
  // reading
  "Espera que acabe.": "Wait for it to finish.", "Usa uma foto JPG, PNG ou WebP.": "Use a JPG, PNG or WebP photo.",
  "A imagem tem mais de 25 MB.": "The image is over 25 MB.", "imagem colada": "pasted image",
  "foto na horizontal: a endireitar · ": "landscape photo: straightening · ",
  "a ler campos e artigos com": "reading fields and items with", "a ler com": "reading with", "o modelo": "the model",
  "endireitada · {turn}": "straightened · {turn}", "endireitada {turn}": "straightened {turn}",
  " · estava de pernas para o ar, endireitei-a": " · it was upside down, I turned it upright",
  " · estava deitada, endireitei-a": " · it was sideways, I turned it upright",
  "lido em": "read in", "Erro ao ler a fatura.": "Error reading the invoice.",
  "Ler outra fatura: escolher a foto": "Read another invoice: choose the photo",
  "Também podes largar a foto em qualquer lado, ou colar com Ctrl+V": "You can also drop the photo anywhere, or paste it with Ctrl+V",
  "não deu · outra vez": "didn't work · again", "próxima": "next", "tentar outra foto": "try another photo",
  "ler outra fatura": "read another invoice", "tirar outra foto": "take another photo", "fotografar outra": "photograph another",
  "JSON copiado": "JSON copied", "copiar json": "copy json", "descarregar csv": "download csv",
  "o modelo não está ligado · liga-o e tenta de novo": "the model is not on · switch it on and try again",
  "tentar de novo": "try again",
  // the photo
  "arrasta o dedo na foto · toca na lupa para a largar": "drag your finger over the photo · tap the loupe to put it down",
  "roda para mais ou menos zoom · Esc ou L para largar a lupa": "scroll for more or less zoom · Esc or L to put the loupe down",
  "toca na lupa para ampliar · toca na foto para a ver em grande": "tap the loupe to magnify · tap the photo to see it large",
  "clica na lupa (ou L) para ampliar · clica na foto para a ver em grande": "click the loupe (or L) to magnify · click the photo to see it large",
  "Largar a lupa (L)": "Put the loupe down (L)", "Pegar na lupa (L)": "Pick up the loupe (L)", "Fatura enviada": "The invoice sent",
  "Foto da fatura em tamanho grande": "The invoice photo, large", "tamanho real": "actual size", "ajustar ao ecrã": "fit to screen",
  "fechar ✕": "close ✕", "Fatura em tamanho grande": "The invoice, large",
  // the slip
  "emitente": "seller", "nif": "tax id", "data": "date", "fatura nº": "invoice no.", "nif cliente": "customer tax id",
  "morada": "address", "total": "total", "iva": "vat", "✓ válido": "✓ valid", "✕ inválido": "✕ invalid",
  "artigos · {n}": "items · {n}", "Não encontrei linhas de artigos.": "I found no item lines.",
  "A soma dos artigos é igual ao total": "The items add up to the total", "confere": "adds up",
  "A soma dos artigos não é igual ao total (descontos ou uma linha mal lida)": "The items don't add up to the total (discounts, or a misread line)",
  "não bate": "doesn't add up", "soma {sum}": "sum {sum}",
  "usar a soma como total": "use the sum as the total", "Não bate: usar a soma, {sum}, como total": "Doesn't add up: use the sum, {sum}, as the total",
  "talão impresso": "printed receipt", "a guardar…": "saving…", "guardado": "saved", "não guardado · tentar de novo": "not saved · try again",
  "campo": "field", "valor": "value", "artigo": "item", "quantidade": "quantity", "categoria": "category",
  // how it works, under the empty reading page
  "como funciona": "how it works", "Uma foto": "One photo", "Lida pelo modelo": "Read by the model",
  "Impressa num talão": "Printed on a slip",
  "Fotografa a fatura, larga-a aqui ou cola-a com Ctrl+V. Pode estar torta ou deitada: a talão endireita-a.":
    "Photograph the invoice, drop it here or paste it with Ctrl+V. It can be crooked or sideways: talão turns it upright.",
  "Emitente, NIF, data, número, total, IVA e cada artigo com a sua categoria, em 5 a 25 segundos.":
    "Seller, tax ID, date, number, total, VAT and every item with its category, in 5 to 25 seconds.",
  "Corriges o que quiseres no próprio talão. Fica no histórico e conta nas despesas.":
    "Fix anything right on the slip. It is kept in the history and counted in your spending.",
  "ver despesas": "see spending", "extrato": "statement",
  "Ainda sem faturas este mês.": "No invoices this month yet.",
  // the foot of every page
  "corte aqui": "cut here", "Faturas e talões, lidos por ti.": "Invoices and receipts, read for you.",
  "lido neste computador": "read on this computer", "lido no teu computador": "read on your computer",
  "documentação da API": "API docs", "documentação": "docs",
  // the end of the empty page, as the end of a receipt
  "gasto registado": "spending recorded", "desde": "since", "atalhos": "shortcuts", "colar uma foto": "paste a photo",
  "pegar na lupa": "pick up the loupe", "largar a lupa": "put the loupe down", "obrigado": "thank you",
  "volte sempre": "come back soon", "talão simplificado": "simplified slip", "nº": "no.",
  // the archive under the reading page
  "sem emitente": "no seller", "ver as {n} faturas →": "see all {n} invoices →",
  // history
  "data da fatura, recentes primeiro": "invoice date, newest first", "data da fatura, antigas primeiro": "invoice date, oldest first",
  "valor, maiores primeiro": "amount, largest first", "emitente, A a Z": "seller, A to Z", "lidas recentemente": "recently read",
  "Histórico": "History", "{n} fatura": "{n} invoice", "{n} faturas": "{n} invoices", " encontrada": " found", " encontradas": " found",
  "procurar emitente, NIF, número, artigo…": "search seller, tax ID, number, item…",
  "procurar emitente, NIF, artigo…": "search seller, tax ID, item…", "Procurar": "Search", "Categoria": "Category",
  "todas as categorias": "all categories", "de": "from", "a": "to", "Ordenar": "Sort", "limpar filtros": "clear filters",
  "exportar csv": "export csv", "csv com artigos": "csv with items", "Nada encontrado com estes filtros.": "Nothing found with these filters.",
  "Ainda não há faturas no histórico.": "No invoices in the history yet.", "Lê a primeira →": "Read the first one →",
  "sem data": "no date", "as últimas faturas, no espeto": "the latest invoices, on the spike",
  "a última, no espeto": "the latest, on the spike", "as últimas {n}, no espeto": "the latest {n}, on the spike",
  "o espeto está vazio": "the spike is empty", "corrigida à mão": "corrected by hand", "mostrar mais ({n})": "show more ({n})", "NIF {nif}": "Tax ID {nif}",
  // one reading
  "← voltar ao histórico": "← back to the history", "a abrir…": "opening…", "lida a {day}": "read on {day}",
  "Sem foto guardada.": "No photo kept.", "As faturas lidas antes do histórico guardavam só os dados.": "Invoices read before the history kept only the data.",
  "← histórico": "← history", "lida com": "read with", " em {s}": " in {s}", "apagar": "delete",
  "Apagar a fatura de {company} do histórico?": "Delete the invoice from {company} from the history?",
  "emitente desconhecido": "an unknown seller", "Fatura apagada": "Invoice deleted",
  "desfazer": "undo", "Fatura": "Invoice", "Fatura de {company}": "Invoice from {company}",
  // batch
  "à espera": "waiting", "a ler…": "reading…", "lida": "read", "erro": "error", "Ler em lote": "Read in batch",
  "Várias fotos de uma vez: são lidas quatro de cada vez e ficam no histórico.": "Several photos at once: they are read four at a time and kept in the history.",
  "Larga aqui as fotos": "Drop the photos here", "escolhe várias": "choose several", "JPG, PNG ou WebP": "JPG, PNG or WebP",
  "de {n} lidas": "of {n} read", "{n} com erro": "{n} with errors", "parar depois destas": "stop after these",
  "continuar": "continue", "tentar de novo as {n} com erro": "retry the {n} that failed", "lida, mas não ficou no histórico": "read, but not kept in the history", "limpar a lista": "clear the list", "ver no histórico": "see in the history",
  "Uma linha por foto, com as que ainda não foram lidas ou deram erro": "One row per photo, including those not read yet or that failed",
  "Uma linha por artigo": "One row per item", "nif emitente": "seller tax id", "ficheiro": "file", "estado": "state",
  "categoria do artigo": "item category", "{n} fotos": "{n} photos", "{n} artigos": "{n} items", "{n} guardadas": "{n} saved",
  "uma linha por fatura": "one row per invoice", "uma linha por artigo": "one row per item", "faltam {n}": "{n} more",
  "mostrar mais": "show more", "exportar tudo": "export everything", "ligado": "on",
  "fatura": "invoice", "encontrada": "found", "encontradas": "found", "fechar": "close", "clica num mês para o abrir": "click a month to open it", "Esta fatura já estava no histórico: não conta duas vezes.": "This invoice was already in the history: it is not counted twice.",
  "{n} já estavam no histórico": "{n} were already in the history", "repetida": "repeated",
  "{n} leitura repetida não conta nas listas nem nas despesas.": "{n} repeated reading is left out of the lists and the spending.",
  "{n} leituras repetidas não contam nas listas nem nas despesas.": "{n} repeated readings are left out of the lists and the spending.",
  "Apagar as {n} leituras repetidas, com as fotos? A fatura original fica.": "Delete the {n} repeated readings, with their photos? The original invoice stays.",
  "Repetidas apagadas": "Repeated ones deleted", "apagar repetidas": "delete repeated",
  "voltar às despesas": "back to spending", "os {n} resultados, no espeto": "the {n} results, on the spike", "o único resultado, no espeto": "the only result, on the spike", "os {n} primeiros resultados, no espeto": "the first {n} results, on the spike", "Ordenar por": "Sort by", "Ordenar:": "Sort:", "Data · mais recentes": "Date · newest first", "Data · mais antigas": "Date · oldest first", "Valor · maior primeiro": "Amount · highest first", "Emitente · A a Z": "Issuer · A to Z", "Lidas há pouco": "Read recently",
  "escolher": "pick", "escolher o ano": "pick the year", "voltar aos dias": "back to the days", "anos anteriores": "earlier years", "anos seguintes": "later years", "hoje": "today", "limpar": "clear", "ano anterior": "previous year", "mês anterior": "previous month", "mês seguinte": "next month", "ano seguinte": "next year", "dia mais caro": "dearest day", "média por dia com compras": "average per day with purchases", "dias com compras": "days with purchases", "de {n}": "of {n}",
  "dia": "day", "dias": "days", "mês": "month", "meses": "months", "ano": "year", "anos": "years",
  "várias fotos": "many photos", "de uma vez": "at once", "quatro a quatro": "four by four",
  "lidas ao mesmo tempo": "read side by side", "no histórico": "in the history", "ficam guardadas": "kept there",
  "O servidor do modelo não está a correr: escolhe um modelo no menu de cima.": "The model server is not running: pick a model in the menu at the top.",
  "O servidor do modelo não está a correr: liga o computador do modelo e carrega em continuar.":
    "The model server is not running: turn on the model's computer and press continue.",
  "JPG, PNG, WebP ou HEIC": "JPG, PNG, WebP or HEIC", "a parar…": "stopping…", "pausado: {error}": "paused: {error}",
  "limpar as lidas": "clear the read ones", "As que ainda não foram lidas ficam na lista": "The ones not read yet stay in the list",
  "1 foto ignorada (não é imagem ou tem mais de 25 MB)": "1 photo skipped (not an image, or over 25 MB)",
  "{n} fotos ignoradas (não são imagens ou têm mais de 25 MB)": "{n} photos skipped (not images, or over 25 MB)",
  // spending
  "este mês": "this month", "mês passado": "last month", "3 meses": "3 months", "este ano": "this year", "tudo": "all",
  "escolher…": "choose…", "Despesas": "Spending", "de {from} a {to}": "from {from} to {to}", "todas as faturas": "all invoices",
  "Período": "Period", "Sem faturas neste período.": "No invoices in this period.", "ver tudo": "see all",
  "ler uma fatura →": "read an invoice →", "gasto": "spent", "faturas": "invoices", "média por fatura": "average per invoice",
  "iva pago": "vat paid", "por categoria": "by category", "por ano": "by year", "por mês": "by month",
  "onde gastas mais": "where you spend most", "a somar as faturas…": "adding up the invoices…",
  // settings
  "Definições": "Settings", "leitura": "reading", "ler os artigos": "read the items",
  "as linhas compradas, com categoria; mais 5 a 10 s por fatura": "the lines bought, each with a category; 5 to 10 s more per invoice",
  "som da impressora": "printer sound", "impressão, rasgão, carimbo e o bip do leitor": "printing, tearing, the stamp and the scanner's beep",
  "modelo": "model", "usar": "use",
  "Trocar fecha o llama-server e arranca o escolhido (cerca de 10 s).": "Switching closes llama-server and starts the chosen one (about 10 s).",
  "Só o computador que corre a app pode trocar de modelo.": "Only the computer running the app can switch models.",
  "os teus dados": "your data", "{n} fatura guardada": "{n} invoice kept", "{n} faturas guardadas": "{n} invoices kept",
  "Ficam só neste computador. As fotos guardadas são a versão endireitada, com cerca de 1600 px.":
    "They stay on this computer only. The photos kept are the upright version, about 1600 px.",
  "Ficam na tua conta; mais ninguém os vê. As fotos guardadas são a versão endireitada, com cerca de 1600 px.":
    "They stay in your account; nobody else sees them. The photos kept are the upright version, about 1600 px.",
  "exportar tudo (json)": "export everything (json)", "faturas (csv)": "invoices (csv)", "artigos (csv)": "items (csv)",
  "apagar o histórico": "delete the history",
  "Apagar as {n} faturas do histórico, com as fotos? Não dá para desfazer.": "Delete the {n} invoices in the history, with their photos? This can't be undone.",
  "Histórico apagado": "History deleted", "api": "api", "Outras apps podem ler faturas com": "Other apps can read invoices with",
  " (com a chave de API)": " (with the API key)", "documentação interativa": "interactive docs", "versão {v}": "version {v}",
  "servidor do modelo": "model server", "a servir {name}": "serving {name}", "parado": "stopped",
  "computador do modelo": "model computer", "desligado": "off", "ligado, a servir {name}": "on, serving {name}", "um modelo": "a model",
  "ligado, mas sem modelo a correr": "on, but no model running",
  "{used} de {quota} MB": "{used} of {quota} MB",
  "Quase sem espaço: «apagar repetidas», aqui em baixo, liberta algum.": "Nearly out of space: “delete repeated”, below, frees some.",
  "Quase sem espaço: apaga faturas antigas no histórico para poderes guardar novas.": "Nearly out of space: delete old invoices in the history to keep new ones.",
  "As faturas são lidas no computador que corre a talão, através de um túnel seguro. Para o ligar, corre lá":
    "Invoices are read on the computer that runs talão, through a secure tunnel. To connect it, run",
  ". O modelo escolhe-se na app local desse computador (porta 8790).": " there. The model is chosen in that computer's local app (port 8790).",
  "conta": "account",
  // signing in (site)
  "Entra para ler faturas e ver as tuas despesas.": "Sign in to read invoices and see your spending.",
  "Cria a tua conta. Só emails autorizados.": "Create your account. Allowed emails only.", "nome": "name", "email": "email",
  "palavra-passe": "password", "entrar": "sign in", "criar conta": "create account", "ainda não tens conta? criar": "no account yet? create one",
  "já tens conta? entrar": "already have an account? sign in", "Email ou palavra-passe errados.": "Wrong email or password.",
  "Este email não tem acesso.": "This email has no access.",
  "Já existe uma conta com este email. Entra com ela.": "There is already an account with this email. Sign in with it.",
  "A palavra-passe precisa de pelo menos 10 caracteres.": "The password needs at least 10 characters.",
  "Não deu. Tenta outra vez.": "That didn't work. Try again.",
  // messages from the server (app/server.py, app/engine.py, site/src)
  "Erro {status}": "Error {status}", "Pedido de outro site recusado.": "Request from another site refused.",
  "Não recebi nenhuma imagem.": "I received no image.", "Só este computador pode trocar de modelo.": "Only this computer can switch models.",
  "Pedido inválido.": "Invalid request.", "Essa fatura não está no histórico.": "That invoice is not in the history.",
  "Essa fatura não tem foto guardada.": "That invoice has no photo kept.", "A fatura é demasiado grande para guardar.": "The invoice is too large to keep.",
  "Para apagar tudo, confirma (confirm=1).": "To delete everything, confirm (confirm=1).", "Pedido desconhecido.": "Unknown request.",
  "Não consegui abrir esta imagem (usa JPG, PNG ou WebP).": "I couldn't open this image (use JPG, PNG or WebP).",
  "O servidor do modelo não está a correr.": "The model server is not running.",
  "O servidor tem um modelo que esta app não conhece.": "The server has a model this app does not know.",
  "Esse modelo não está disponível neste computador.": "That model is not available on this computer.",
  "Espera que a leitura em curso acabe.": "Wait for the current reading to finish.",
  "O servidor do modelo não arrancou; vê a janela do llama-server.": "The model server did not start; look at the llama-server window.",
  "Tens de entrar na tua conta.": "You need to sign in.", "Erro no servidor. Tenta outra vez.": "Server error. Try again.",
  "O computador com o modelo não está ligado. Liga-o e corre .\\scripts\\tunnel.ps1.": "The computer with the model is not connected. Switch it on and run .\\scripts\\tunnel.ps1.",
  "O modelo não está a correr no computador. Escolhe um modelo na app local (porta 8790).": "The model is not running on the computer. Pick a model in the local app (port 8790).",
  "O computador está a trocar de modelo. Tenta daqui a um minuto.": "The computer is switching models. Try again in a minute.",
  "Não consegui abrir esta imagem. Usa JPEG, PNG ou WebP.": "I couldn't open this image. Use JPEG, PNG or WebP.",
  "A imagem é demasiado grande.": "The image is too large.",
  "O modelo está ocupado; tenta daqui a pouco.": "The model is busy; try again shortly.",
  "O modelo demorou demasiado a responder.": "The model took too long to answer.",
  "Esta foto é grande demais e o browser não a consegue reduzir (HEIC). Converte-a para JPG.": "This photo is too large and the browser cannot shrink it (HEIC). Convert it to JPG.",
  // what a screen reader hears while reading, and the photo as a button
  "A ler a fatura…": "Reading the invoice…", "Lida em {s}.": "Read in {s}.",
  "Ver a foto da fatura em tamanho grande": "View the invoice photo at full size",
  "O computador recusou a chave da API (TALAO_API_KEY diferente nos dois lados).": "The computer refused the API key (TALAO_API_KEY differs on the two sides).",
  "O computador do modelo respondeu com um erro.": "The model's computer answered with an error.",
  "O computador do modelo respondeu com um redirecionamento, que não sigo.": "The model's computer answered with a redirect, which I don't follow.",
  "O computador do modelo está ocupado. Tenta daqui a pouco.": "The model's computer is busy. Try again in a moment.",
  "O computador está a servir um modelo que a talão não conhece. Escolhe um modelo na app local (porta 8790).": "The computer is serving a model talão doesn't know. Pick a model in the local app (port 8790).",
  "O modelo não arrancou no computador. Vê a janela do llama-server e tenta outra vez.": "The model didn't start on the computer. Check the llama-server window and try again.",
  "Os artigos da fatura têm de ser uma lista.": "The invoice's items must be a list.",
  "Cada artigo da fatura tem de ser um objeto.": "Each invoice item must be an object.",
  "A fatura tem artigos a mais (máximo 200).": "The invoice has too many items (200 at most).",
  "A fatura tem texto a mais para guardar (máximo 64 KB, sem a foto).": "The invoice has too much text to keep (64 KB at most, without the photo).",
  "O modelo troca-se no computador que o corre (na app local, porta 8790).": "The model is switched on the computer that runs it (in the local app, port 8790).",
  "A imagem é demasiado grande (máximo 4 MB depois de reduzida).": "The image is too large (4 MB at most after shrinking).",
  "Este email não tem acesso. Pede a quem gere a talão para o autorizar.": "This email has no access. Ask whoever runs talão to allow it.",
  // categories (src/invoice_items.py; the data keeps the Portuguese name)
  "alimentação": "groceries", "restauração": "eating out", "transportes": "transport", "saúde": "health",
  "higiene e beleza": "personal care", "casa": "home", "animais": "pets", "eletrónica": "electronics",
  "vestuário": "clothing", "lazer": "leisure", "serviços": "services", "compras gerais": "general shopping",
  "sem categoria": "no category",
};

// Server messages with a part that changes.
const EN_PATTERNS: [RegExp, string][] = [
  [/^A trocar para (.+); tenta daqui a pouco\.$/, "Switching to $1; try again shortly."],
  [/^Já estou a trocar para (.+)\.$/, "Already switching to $1."],
  [/^Erro ao ler a fatura: (.+)$/, "Error reading the invoice: $1"],
];

export function t(text: string, vars?: Record<string, string | number>): string {
  let out = text;
  if (current === "en") {
    out = EN[text] ?? text;
    if (out === text) for (const [pattern, english] of EN_PATTERNS) if (pattern.test(text)) { out = text.replace(pattern, english); break; }
  }
  return vars ? out.replace(/\{(\w+)\}/g, (match, key: string) => (key in vars ? String(vars[key]) : match)) : out;
}

/** For dates and numbers. */
export const locale = () => (current === "en" ? "en-GB" : "pt-PT");
export const lang = () => current;

function initial(): Lang {
  try {
    const stored = localStorage.getItem(KEY);
    if (stored === "pt" || stored === "en") return stored;
  } catch { /* storage blocked */ }
  return (navigator.language || "pt").toLowerCase().startsWith("pt") ? "pt" : "en";
}

interface LangValue { lang: Lang; setLang: (lang: Lang) => void }
const LangContext = createContext<LangValue>({ lang: "pt", setLang: () => {} });

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [value, setValue] = useState<Lang>(initial);
  current = value; // before the children render
  useEffect(() => {
    document.documentElement.lang = value;
    try { localStorage.setItem(KEY, value); } catch { /* storage blocked */ }
  }, [value]);
  const setLang = useCallback((next: Lang) => setValue(next), []);
  const context = useMemo(() => ({ lang: value, setLang }), [value, setLang]);
  return <LangContext.Provider value={context}>{children}</LangContext.Provider>;
}

export const useLang = () => useContext(LangContext);

/** t, in a component that shows the new language as soon as it changes. */
export function useT(): typeof t {
  useContext(LangContext);
  return t;
}

/** PT | EN, in the header. */
export function LangSwitch() {
  const { lang: active, setLang } = useLang();
  return (
    <div className="lang tool" role="group" aria-label={t("Língua")}>
      {(["pt", "en"] as const).map((option) => (
        <button key={option} type="button" aria-pressed={active === option} onClick={() => setLang(option)}
          title={option === "pt" ? "Português" : "English"}>{option}</button>
      ))}
    </div>
  );
}
