# APX Reserve Document Scraper

Script Python para baixar automaticamente todos os documentos de projetos listados no registro público da [Climate Action Reserve (APX)](https://thereserve2.apx.com/myModule/rpt/myrpt.asp?r=111).

## Instalação

```bash
pip install -r requirements.txt
```

## Uso

```bash
# Baixar todos os projetos no diretório atual
python scraper.py

# Baixar para uma pasta específica
python scraper.py -o ./downloads

# Modo verboso
python scraper.py --verbose

# Retomar download (pula projetos já baixados)
python scraper.py --resume

# Limitar a 10 projetos (útil para teste)
python scraper.py --limit 10

# Ajustar delay entre requests (padrão: 1.5s)
python scraper.py --delay 2.0
```

## Estrutura de saída

```
./
├── CAR1957/
│   ├── documento1.pdf
│   └── documento2.pdf
├── CAR1458/
│   ├── relatorio.pdf
│   └── verificacao.pdf
├── CAR1460/
│   └── (vazio se sem documentos)
└── scraper.log
```

## Opções

| Flag | Descrição |
|------|-----------|
| `-o, --output` | Diretório de saída (padrão: `.`) |
| `-v, --verbose` | Logs detalhados |
| `--resume` | Pula projetos já baixados |
| `--delay` | Segundos entre requests (padrão: 1.5) |
| `--limit` | Número máximo de projetos (0 = todos) |
