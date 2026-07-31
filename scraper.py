"""
APX Reserve Document Scraper
Baixa todos os documentos de projetos listados no registro público da Climate Action Reserve.
"""

import argparse
import logging
import os
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# Configuração base
BASE_URL = "https://thereserve2.apx.com"
PROJECT_LIST_URL = f"{BASE_URL}/myModule/rpt/myrpt.asp?r=111"
OUTPUT_DIR = Path(".")
REQUEST_DELAY = 1.5  # segundos entre requests
REQUEST_TIMEOUT = 30  # segundos para páginas
DOWNLOAD_TIMEOUT = 120  # segundos para downloads
MAX_RETRIES = 3
USER_AGENT = "APX-Reserve-Document-Scraper/1.0"

# Logger
logger = logging.getLogger(__name__)


def setup_logging(verbose: bool = False) -> None:
    """Configura logging para console e arquivo."""
    level = logging.DEBUG if verbose else logging.INFO
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)

    # File handler
    file_handler = logging.FileHandler("scraper.log", encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)


def create_session() -> requests.Session:
    """Cria uma sessão HTTP com headers padrão."""
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
    )
    return session


def _extract_projects_from_page(soup: BeautifulSoup) -> list[dict]:
    """Extrai projetos de uma página já parseada."""
    projects = []
    doc_links = soup.find_all("a", href=lambda h: h and "TabDocuments" in h)

    for link in doc_links:
        href = link.get("href", "")
        if "id1=" not in href:
            continue

        id_num = href.split("id1=")[1].split("&")[0]
        project_id = f"CAR{id_num}"
        docs_url = BASE_URL + href if href.startswith("/") else href

        # Extrair nome do projeto a partir da linha da tabela
        row = link.find_parent("tr")
        project_name = ""
        if row:
            tds = row.find_all("td")
            # O nome do projeto geralmente está na coluna "Project Name" (6ª coluna, index 5)
            # Mas é mais confiável procurar o link com o nome do projeto
            name_link = row.find("a", href=lambda h: h and "TabDocuments" not in str(h)
                                 and "TabProjectEmissions" not in str(h)
                                 and "javascript" not in str(h))
            if name_link:
                project_name = name_link.get_text(strip=True)
            elif len(tds) > 5:
                project_name = tds[5].get_text(strip=True)

        projects.append({
            "project_id": project_id,
            "id_num": id_num,
            "name": project_name,
            "docs_url": docs_url,
        })

    return projects


def _get_total_pages(soup: BeautifulSoup, html_text: str) -> int:
    """Extrai o número total de páginas do JavaScript da página."""
    match = re.search(r'ThePage > (\d+)', html_text)
    if match:
        return int(match.group(1))
    return 1


def _get_pagination_token(soup: BeautifulSoup) -> str:
    """Extrai o token c16e necessário para paginação."""
    c16e_input = soup.find("input", attrs={"name": "c16e"})
    return c16e_input.get("value", "") if c16e_input else ""


def fetch_project_list(session: requests.Session) -> list[dict]:
    """
    Faz scrape da página principal e extrai a lista de projetos.
    Itera por todas as páginas usando paginação via POST.
    Retorna lista de dicts com project_id, id_num, name e docs_url.
    """
    all_projects = []

    # Página 1 via GET
    logger.info("Acessando página principal...")
    resp = session.get(PROJECT_LIST_URL, timeout=REQUEST_TIMEOUT)
    resp.encoding = "utf-8"
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    total_pages = _get_total_pages(soup, resp.text)
    c16e_token = _get_pagination_token(soup)

    logger.info(f"Total de páginas detectado: {total_pages}")

    # Extrair projetos da página 1
    page1_projects = _extract_projects_from_page(soup)
    all_projects.extend(page1_projects)
    logger.info(f"Página 1/{total_pages}: {len(page1_projects)} projetos extraídos")

    # Iterar pelas demais páginas via POST
    for page_num in range(2, total_pages + 1):
        time.sleep(REQUEST_DELAY)

        form_data = {
            "r": "111",
            "c16e": c16e_token,
            "X999mydata": "Stamp_0",
            "X999tablenumber": "2",
            "X999csv": "",
            "X999sort": "",
            "X999action": "search",
            "X999actionfield": "",
            "X999field": "",
            "X999paging": "On",
            "X999whichpage": str(page_num),
            "X999myquery": "",
        }

        try:
            resp = session.post(
                f"{BASE_URL}/myModule/rpt/myrpt.asp",
                data=form_data,
                timeout=REQUEST_TIMEOUT,
            )
            resp.encoding = "utf-8"
            resp.raise_for_status()

            soup = BeautifulSoup(resp.text, "html.parser")
            page_projects = _extract_projects_from_page(soup)
            all_projects.extend(page_projects)
            logger.info(f"Página {page_num}/{total_pages}: {len(page_projects)} projetos extraídos")

            if len(page_projects) == 0:
                logger.warning(f"Página {page_num} retornou 0 projetos. Possível erro de sessão.")
                # Tentar renovar o token
                resp_retry = session.get(PROJECT_LIST_URL, timeout=REQUEST_TIMEOUT)
                resp_retry.encoding = "utf-8"
                soup_retry = BeautifulSoup(resp_retry.text, "html.parser")
                c16e_token = _get_pagination_token(soup_retry)
                logger.info("Token renovado, tentando novamente...")
                time.sleep(REQUEST_DELAY)

                form_data["c16e"] = c16e_token
                resp = session.post(
                    f"{BASE_URL}/myModule/rpt/myrpt.asp",
                    data=form_data,
                    timeout=REQUEST_TIMEOUT,
                )
                resp.encoding = "utf-8"
                soup = BeautifulSoup(resp.text, "html.parser")
                page_projects = _extract_projects_from_page(soup)
                all_projects.extend(page_projects)
                logger.info(f"Página {page_num}/{total_pages} (retry): {len(page_projects)} projetos")

        except requests.RequestException as e:
            logger.error(f"Erro ao acessar página {page_num}: {e}")
            continue

    # Deduplificar (página 1 GET pode ter projetos que aparecem na paginação POST)
    seen = set()
    unique_projects = []
    for project in all_projects:
        if project["project_id"] not in seen:
            seen.add(project["project_id"])
            unique_projects.append(project)

    logger.info(f"Total de projetos extraídos: {len(unique_projects)} (únicos)")
    return unique_projects


def fetch_document_links(session: requests.Session, docs_url: str) -> list[dict]:
    """
    Acessa a página de documentos de um projeto e extrai links de download.
    Parseia as chamadas JavaScript onDocuments(fileID, idKey, docType) para
    construir as URLs de download.
    Retorna lista de dicts com filename, download_url, doc_type e category.
    """
    try:
        resp = session.get(docs_url, timeout=REQUEST_TIMEOUT)
        resp.encoding = "utf-8"
        resp.raise_for_status()
    except requests.RequestException as e:
        logger.error(f"Erro ao acessar página de documentos: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    documents = []

    # Encontrar todos os links com chamadas onDocuments(fileID, idKey, docType)
    pattern = re.compile(r"onDocuments\(\s*(\d+)\s*,\s*'([^']+)'\s*,\s*(\d+)\s*\)")

    for link in soup.find_all("a", href=True):
        href = link.get("href", "")
        match = pattern.search(href)
        if not match:
            continue

        file_id = match.group(1)
        id_key = match.group(2)
        doc_type_id = match.group(3)

        filename = link.get_text(strip=True)
        download_url = f"{BASE_URL}/mymodule/ProjectDoc/Project_ViewFile.asp?FileID={file_id}&IDKEY={id_key}"

        # Extrair informações adicionais da linha da tabela (doc type, category)
        doc_type = ""
        category = ""
        row = link.find_parent("tr")
        if row:
            cells = row.find_all("td")
            # Colunas esperadas: Vintage, Documents, Document Type, Document Category, Upload Date, Uploaded by
            if len(cells) >= 4:
                doc_type = cells[2].get_text(strip=True) if len(cells) > 2 else ""
                category = cells[3].get_text(strip=True) if len(cells) > 3 else ""

        documents.append({
            "filename": filename,
            "download_url": download_url,
            "file_id": file_id,
            "doc_type": doc_type,
            "category": category,
        })

    logger.debug(f"  {len(documents)} documentos encontrados")
    return documents


def _sanitize_filename(filename: str) -> str:
    """Remove caracteres inválidos do nome de arquivo e limita o tamanho."""
    # Remover caracteres proibidos em Windows/Linux
    invalid_chars = r'<>:"/\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, "_")
    # Remover caracteres de controle
    filename = re.sub(r'[\x00-\x1f\x7f]', '', filename)
    # Remover espaços no início/fim e pontos no final
    filename = filename.strip().rstrip(".")
    # Limitar tamanho (255 chars é o máximo em muitos sistemas)
    if len(filename) > 200:
        name, ext = os.path.splitext(filename)
        filename = name[:200 - len(ext)] + ext
    # Fallback se ficou vazio
    if not filename:
        filename = "documento_sem_nome"
    return filename


def _get_filename_from_response(resp: requests.Response, fallback: str) -> str:
    """Extrai o nome do arquivo do header Content-Disposition ou usa fallback."""
    cd = resp.headers.get("Content-Disposition", "")
    if cd:
        # Tentar extrair filename="..." ou filename*=UTF-8''...
        match = re.search(r'filename\*?=["\']?(?:UTF-8\'\')?([^"\';\r\n]+)', cd, re.IGNORECASE)
        if match:
            from urllib.parse import unquote
            return unquote(match.group(1).strip().strip('"').strip("'"))
    return fallback


def download_file(session: requests.Session, url: str, save_path: Path) -> bool:
    """
    Baixa um arquivo via streaming e salva no caminho especificado.
    Usa retry logic com backoff exponencial.
    Retorna True se sucesso, False se falha.
    """
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(url, stream=True, timeout=DOWNLOAD_TIMEOUT)
            resp.raise_for_status()

            # Verificar se a resposta parece ser um arquivo válido
            content_type = resp.headers.get("Content-Type", "")
            if "text/html" in content_type and resp.headers.get("Content-Length", "0") == "0":
                logger.warning(f"  Resposta HTML inesperada para download: {url}")
                return False

            # Criar diretório pai se necessário
            save_path.parent.mkdir(parents=True, exist_ok=True)

            # Resolver nome final do arquivo a partir do Content-Disposition
            final_filename = _get_filename_from_response(resp, save_path.name)
            final_filename = _sanitize_filename(final_filename)
            final_path = save_path.parent / final_filename

            # Evitar sobrescrever arquivo existente com mesmo nome
            if final_path.exists():
                name, ext = os.path.splitext(final_filename)
                counter = 1
                while final_path.exists():
                    final_path = save_path.parent / f"{name}_{counter}{ext}"
                    counter += 1

            # Download com streaming
            with open(final_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)

            file_size = final_path.stat().st_size
            if file_size == 0:
                logger.warning(f"  Arquivo vazio baixado: {final_path.name}")
                final_path.unlink()
                return False

            logger.debug(f"  Baixado: {final_path.name} ({file_size:,} bytes)")
            return True

        except requests.Timeout:
            logger.warning(f"  Timeout ao baixar (tentativa {attempt}/{MAX_RETRIES}): {url}")
        except requests.RequestException as e:
            logger.warning(f"  Erro ao baixar (tentativa {attempt}/{MAX_RETRIES}): {e}")
        except OSError as e:
            logger.error(f"  Erro ao salvar arquivo: {e}")
            return False

        # Backoff exponencial entre tentativas
        if attempt < MAX_RETRIES:
            wait_time = 2 ** attempt
            logger.debug(f"  Aguardando {wait_time}s antes de tentar novamente...")
            time.sleep(wait_time)

    logger.error(f"  Falha após {MAX_RETRIES} tentativas: {url}")
    return False


def process_project(session: requests.Session, project: dict, output_dir: Path, delay: float = REQUEST_DELAY) -> dict:
    """
    Processa um projeto: cria pasta, busca documentos, baixa arquivos.
    Retorna dict com estatísticas do processamento.
    """
    project_id = project.get("project_id", "unknown")
    docs_url = project.get("docs_url", "")
    result = {
        "project_id": project_id,
        "name": project.get("name", ""),
        "total_docs": 0,
        "downloaded": 0,
        "failed": 0,
        "failed_files": [],
    }

    # Criar subpasta do projeto (mesmo que vazia)
    project_dir = output_dir / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    if not docs_url:
        logger.warning(f"  {project_id}: sem URL de documentos")
        return result

    # Buscar lista de documentos
    documents = fetch_document_links(session, docs_url)
    result["total_docs"] = len(documents)

    if not documents:
        logger.info(f"  {project_id}: nenhum documento disponível")
        return result

    logger.info(f"  {project_id}: {len(documents)} documentos para baixar")

    # Baixar cada documento
    for doc in documents:
        filename = doc["filename"]
        url = doc["download_url"]
        save_path = project_dir / filename

        success = download_file(session, url, save_path)
        if success:
            result["downloaded"] += 1
        else:
            result["failed"] += 1
            result["failed_files"].append(filename)

        # Delay entre downloads para não sobrecarregar o servidor
        time.sleep(delay * 0.5)

    logger.info(
        f"  {project_id}: {result['downloaded']}/{result['total_docs']} baixados"
        + (f" ({result['failed']} falhas)" if result["failed"] > 0 else "")
    )
    return result


def main():
    parser = argparse.ArgumentParser(
        description="Baixa documentos de projetos do registro APX da Climate Action Reserve.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exemplos de uso:
  python scraper.py                    # Baixa todos os projetos no diretório atual
  python scraper.py -o ./downloads     # Baixa para pasta específica
  python scraper.py --verbose          # Modo verboso com mais detalhes
  python scraper.py --resume           # Retoma download, pulando pastas existentes
        """,
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        default=".",
        help="Diretório de saída para as subpastas dos projetos (padrão: diretório atual)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Ativa modo verboso com logs detalhados",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Retoma download, pulando projetos que já possuem pasta com arquivos",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=REQUEST_DELAY,
        help=f"Delay entre requests em segundos (padrão: {REQUEST_DELAY})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limitar número de projetos a processar (0 = todos)",
    )

    args = parser.parse_args()

    setup_logging(verbose=args.verbose)
    logger.info("APX Reserve Document Scraper iniciado")
    logger.info(f"Diretório de saída: {os.path.abspath(args.output)}")

    output_path = Path(args.output)
    output_path.mkdir(parents=True, exist_ok=True)

    session = create_session()

    # Buscar lista de projetos
    logger.info("Buscando lista de projetos...")
    projects = fetch_project_list(session)
    logger.info(f"Total de projetos encontrados: {len(projects)}")

    if args.limit > 0:
        projects = projects[: args.limit]
        logger.info(f"Limitado a {args.limit} projetos")

    # Processar cada projeto
    results = []
    skipped = 0
    for i, project in enumerate(projects, 1):
        project_id = project.get("project_id", "?")
        logger.info(f"[{i}/{len(projects)}] {project_id}")

        if args.resume:
            project_dir = output_path / project_id
            if project_dir.exists() and any(project_dir.iterdir()):
                logger.info(f"  Pulando (já existe com arquivos)")
                skipped += 1
                continue

        result = process_project(session, project, output_path, delay=args.delay)
        results.append(result)

        # Delay entre projetos
        time.sleep(args.delay)

    # Relatório final
    total_downloaded = sum(r["downloaded"] for r in results)
    total_failed = sum(r["failed"] for r in results)
    total_docs = sum(r["total_docs"] for r in results)
    projects_with_failures = [r for r in results if r["failed"] > 0]

    logger.info("")
    logger.info("=" * 50)
    logger.info("RELATÓRIO FINAL")
    logger.info("=" * 50)
    logger.info(f"  Projetos processados: {len(results)}")
    if skipped > 0:
        logger.info(f"  Projetos pulados (resume): {skipped}")
    logger.info(f"  Total de documentos:  {total_docs}")
    logger.info(f"  Documentos baixados:  {total_downloaded}")
    logger.info(f"  Falhas de download:   {total_failed}")

    if projects_with_failures:
        logger.info("")
        logger.info("Projetos com falhas:")
        for r in projects_with_failures:
            logger.info(f"  {r['project_id']}: {r['failed']} falha(s)")
            for fname in r["failed_files"]:
                logger.info(f"    - {fname}")

    logger.info("=" * 50)


if __name__ == "__main__":
    main()
