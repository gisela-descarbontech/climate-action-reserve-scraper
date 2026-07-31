"""
APX Reserve Document Scraper - VERSÃO RÁPIDA (paralela)
Usa ThreadPoolExecutor para processar múltiplos projetos simultaneamente.
"""

import argparse
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Lock

import requests
from bs4 import BeautifulSoup

# Configuração base
BASE_URL = "https://thereserve2.apx.com"
PROJECT_LIST_URL = f"{BASE_URL}/myModule/rpt/myrpt.asp?r=111"
REQUEST_DELAY = 1.5  # segundos entre requests de paginação
REQUEST_TIMEOUT = 30  # segundos para páginas
DOWNLOAD_TIMEOUT = 120  # segundos para downloads
MAX_RETRIES = 3
USER_AGENT = "APX-Reserve-Document-Scraper/1.0"

# Logger thread-safe
logger = logging.getLogger(__name__)
log_lock = Lock()


def setup_logging(verbose: bool = False) -> None:
    """Configura logging para console e arquivo."""
    level = logging.DEBUG if verbose else logging.INFO
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)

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

        row = link.find_parent("tr")
        project_name = ""
        if row:
            name_link = row.find("a", href=lambda h: h and "TabDocuments" not in str(h)
                                 and "TabProjectEmissions" not in str(h)
                                 and "javascript" not in str(h))
            if name_link:
                project_name = name_link.get_text(strip=True)

        projects.append({
            "project_id": project_id,
            "id_num": id_num,
            "name": project_name,
            "docs_url": docs_url,
        })

    return projects


def _get_total_pages(html_text: str) -> int:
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
    """Faz scrape da página principal e extrai a lista de projetos (todas as páginas)."""
    all_projects = []

    logger.info("Acessando página principal...")
    resp = session.get(PROJECT_LIST_URL, timeout=REQUEST_TIMEOUT)
    resp.encoding = "utf-8"
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    total_pages = _get_total_pages(resp.text)
    c16e_token = _get_pagination_token(soup)

    logger.info(f"Total de páginas detectado: {total_pages}")

    page1_projects = _extract_projects_from_page(soup)
    all_projects.extend(page1_projects)
    logger.info(f"Página 1/{total_pages}: {len(page1_projects)} projetos extraídos")

    for page_num in range(2, total_pages + 1):
        time.sleep(0.5)  # Delay reduzido para listagem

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
                logger.warning(f"Página {page_num} retornou 0 projetos. Renovando token...")
                resp_retry = session.get(PROJECT_LIST_URL, timeout=REQUEST_TIMEOUT)
                resp_retry.encoding = "utf-8"
                soup_retry = BeautifulSoup(resp_retry.text, "html.parser")
                c16e_token = _get_pagination_token(soup_retry)
                time.sleep(1)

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

        except requests.RequestException as e:
            logger.error(f"Erro ao acessar página {page_num}: {e}")
            continue

    # Deduplificar
    seen = set()
    unique_projects = []
    for project in all_projects:
        if project["project_id"] not in seen:
            seen.add(project["project_id"])
            unique_projects.append(project)

    logger.info(f"Total de projetos extraídos: {len(unique_projects)} (únicos)")
    return unique_projects


def fetch_document_links(session: requests.Session, docs_url: str) -> list[dict]:
    """Acessa a página de documentos e extrai links de download."""
    try:
        resp = session.get(docs_url, timeout=REQUEST_TIMEOUT)
        resp.encoding = "utf-8"
        resp.raise_for_status()
    except requests.RequestException as e:
        logger.error(f"Erro ao acessar página de documentos: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    documents = []

    pattern = re.compile(r"onDocuments\(\s*(\d+)\s*,\s*'([^']+)'\s*,\s*(\d+)\s*\)")

    for link in soup.find_all("a", href=True):
        href = link.get("href", "")
        match = pattern.search(href)
        if not match:
            continue

        file_id = match.group(1)
        id_key = match.group(2)

        filename = link.get_text(strip=True)
        download_url = f"{BASE_URL}/mymodule/ProjectDoc/Project_ViewFile.asp?FileID={file_id}&IDKEY={id_key}"

        doc_type = ""
        category = ""
        row = link.find_parent("tr")
        if row:
            cells = row.find_all("td")
            if len(cells) >= 4:
                doc_type = cells[2].get_text(strip=True)
                category = cells[3].get_text(strip=True)

        documents.append({
            "filename": filename,
            "download_url": download_url,
            "file_id": file_id,
            "doc_type": doc_type,
            "category": category,
        })

    return documents


def _sanitize_filename(filename: str) -> str:
    """Remove caracteres inválidos do nome de arquivo."""
    invalid_chars = r'<>:"/\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, "_")
    filename = re.sub(r'[\x00-\x1f\x7f]', '', filename)
    filename = filename.strip().rstrip(".")
    if len(filename) > 200:
        name, ext = os.path.splitext(filename)
        filename = name[:200 - len(ext)] + ext
    if not filename:
        filename = "documento_sem_nome"
    return filename


def _get_filename_from_response(resp: requests.Response, fallback: str) -> str:
    """Extrai o nome do arquivo do header Content-Disposition."""
    cd = resp.headers.get("Content-Disposition", "")
    if cd:
        match = re.search(r'filename\*?=["\']?(?:UTF-8\'\')?([^"\';\r\n]+)', cd, re.IGNORECASE)
        if match:
            from urllib.parse import unquote
            return unquote(match.group(1).strip().strip('"').strip("'"))
    return fallback


def download_file(session: requests.Session, url: str, save_path: Path) -> bool:
    """Baixa um arquivo via streaming com retry."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(url, stream=True, timeout=DOWNLOAD_TIMEOUT)
            resp.raise_for_status()

            content_type = resp.headers.get("Content-Type", "")
            if "text/html" in content_type and resp.headers.get("Content-Length", "0") == "0":
                return False

            save_path.parent.mkdir(parents=True, exist_ok=True)

            final_filename = _get_filename_from_response(resp, save_path.name)
            final_filename = _sanitize_filename(final_filename)
            final_path = save_path.parent / final_filename

            if final_path.exists():
                name, ext = os.path.splitext(final_filename)
                counter = 1
                while final_path.exists():
                    final_path = save_path.parent / f"{name}_{counter}{ext}"
                    counter += 1

            with open(final_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):  # 64KB chunks (maior = mais rápido)
                    if chunk:
                        f.write(chunk)

            file_size = final_path.stat().st_size
            if file_size == 0:
                final_path.unlink()
                return False

            return True

        except requests.Timeout:
            logger.debug(f"  Timeout (tentativa {attempt}/{MAX_RETRIES})")
        except requests.RequestException as e:
            logger.debug(f"  Erro (tentativa {attempt}/{MAX_RETRIES}): {e}")
        except OSError as e:
            logger.error(f"  Erro ao salvar: {e}")
            return False

        if attempt < MAX_RETRIES:
            time.sleep(2 ** attempt)

    return False


def process_project(project: dict, output_dir: Path, delay: float) -> dict:
    """Processa um projeto completo: busca docs + download. Usa sessão própria por thread."""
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

    project_dir = output_dir / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    if not docs_url:
        return result

    # Cada thread usa sua própria sessão HTTP
    session = create_session()

    try:
        documents = fetch_document_links(session, docs_url)
        result["total_docs"] = len(documents)

        if not documents:
            return result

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

            # Delay mínimo entre downloads do mesmo projeto
            time.sleep(delay)

    except Exception as e:
        logger.error(f"  Erro inesperado em {project_id}: {e}")
    finally:
        session.close()

    return result


# Contadores globais thread-safe
progress_lock = Lock()
progress_count = 0


def main():
    global progress_count

    parser = argparse.ArgumentParser(
        description="Baixa documentos de projetos do registro APX (versão rápida com paralelismo).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-o", "--output", type=str, default=".",
                        help="Diretório de saída (padrão: diretório atual)")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Modo verboso")
    parser.add_argument("--resume", action="store_true",
                        help="Pula projetos que já possuem pasta com arquivos")
    parser.add_argument("--delay", type=float, default=0.3,
                        help="Delay entre downloads de um mesmo projeto em segundos (padrão: 0.3)")
    parser.add_argument("--limit", type=int, default=0,
                        help="Limitar número de projetos (0 = todos)")
    parser.add_argument("--workers", type=int, default=5,
                        help="Número de threads paralelas (padrão: 5)")

    args = parser.parse_args()

    setup_logging(verbose=args.verbose)
    logger.info("APX Reserve Document Scraper (FAST) iniciado")
    logger.info(f"Workers: {args.workers} | Delay: {args.delay}s | Output: {os.path.abspath(args.output)}")

    output_path = Path(args.output)
    output_path.mkdir(parents=True, exist_ok=True)

    session = create_session()

    # Buscar lista de projetos
    logger.info("Buscando lista de projetos...")
    projects = fetch_project_list(session)
    session.close()
    logger.info(f"Total de projetos encontrados: {len(projects)}")

    if args.limit > 0:
        projects = projects[:args.limit]
        logger.info(f"Limitado a {args.limit} projetos")

    # Filtrar projetos já baixados (resume)
    if args.resume:
        original_count = len(projects)
        projects = [
            p for p in projects
            if not (output_path / p["project_id"]).exists()
            or not any((output_path / p["project_id"]).iterdir())
        ]
        skipped = original_count - len(projects)
        logger.info(f"Resume: pulando {skipped} projetos já baixados, restam {len(projects)}")
    else:
        skipped = 0

    if not projects:
        logger.info("Nenhum projeto para processar.")
        return

    # Processar em paralelo
    results = []
    progress_count = 0
    total = len(projects)

    logger.info(f"Iniciando download de {total} projetos com {args.workers} workers...")

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(process_project, project, output_path, args.delay): project
            for project in projects
        }

        for future in as_completed(futures):
            project = futures[future]
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                logger.error(f"Erro em {project['project_id']}: {e}")
                results.append({
                    "project_id": project["project_id"],
                    "total_docs": 0,
                    "downloaded": 0,
                    "failed": 0,
                    "failed_files": [],
                })

            with progress_lock:
                progress_count += 1
                if progress_count % 10 == 0 or progress_count == total:
                    done_docs = sum(r["downloaded"] for r in results)
                    logger.info(f"Progresso: {progress_count}/{total} projetos | {done_docs} docs baixados")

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
        logger.info(f"Projetos com falhas ({len(projects_with_failures)}):")
        for r in projects_with_failures[:20]:
            logger.info(f"  {r['project_id']}: {r['failed']} falha(s)")
            for fname in r["failed_files"][:3]:
                logger.info(f"    - {fname}")

    logger.info("=" * 50)


if __name__ == "__main__":
    main()
