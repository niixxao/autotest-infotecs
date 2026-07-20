import argparse
import asyncio
import re
import sys
import time
from typing import List, Dict, Union

import aiohttp


# Регулярное выражение для проверки формата URL
URL_PATTERN = re.compile(
    r"^(?:http|ftp)s?://"  # http:// or https://
    r"(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+(?:[A-Z]{2,6}\.?|[A-Z0-9-]{2,}\.?)|"  # domain...
    r"localhost|"  # localhost...
    r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})"  # ...or ip
    r"(?::\d+)?"  # optional port
    r"(?:/?|[/?]\S+)$",
    re.IGNORECASE,
)


def validate_url(url: str) -> bool:
    """Проверяет URL на соответствие формату."""
    return re.match(URL_PATTERN, url) is not None


async def make_request(session: aiohttp.ClientSession, url: str) -> Dict[str, Union[float, str]]:
    """Выполняет один HTTP-запрос и возвращает результат."""
    start_time = time.time()
    result = {"url": url, "status": "Error", "time": 0.0}
    try:
        async with session.get(url, timeout=10) as response:
            result["time"] = time.time() - start_time
            if 200 <= response.status < 400:
                result["status"] = "Success"
            elif 400 <= response.status < 600:
                result["status"] = "Failed"
    except aiohttp.ClientError as e:
        pass
    except asyncio.TimeoutError:
         pass
    except Exception as e:
        print(f"Произошла непредвиденная ошибка при запросе к {url}: {e}", file=sys.stderr)

    return result


async def benchmark_host(session: aiohttp.ClientSession, url: str, count: int) -> Dict[str, Union[str, int, float]]:
    """Выполняет серию запросов к одному хосту и собирает статистику."""
    tasks = [make_request(session, url) for _ in range(count)]
    results = await asyncio.gather(*tasks)

    stats = {
        "Host": url,
        "Success": 0,
        "Failed": 0,
        "Errors": 0,
        "Min": float('inf'),
        "Max": 0.0,
        "Avg": 0.0,
    }

    total_time = 0.0
    successful_requests = 0

    for res in results:
        if res["status"] == "Success":
            stats["Success"] += 1
            time_taken = res["time"]
            stats["Min"] = min(stats["Min"], time_taken)
            stats["Max"] = max(stats["Max"], time_taken)
            total_time += time_taken
            successful_requests += 1
        elif res["status"] == "Failed":
            stats["Failed"] += 1
        else:
            stats["Errors"] += 1

    if successful_requests > 0:
        stats["Avg"] = total_time / successful_requests
    else:
        stats["Min"] = 0.0  # Сбрасываем Min, если не было успешных запросов

    return stats


async def run_benchmark(hosts: List[str], count: int) -> List[Dict]:
    """Запускает бенчмарк для списка хостов."""
    async with aiohttp.ClientSession() as session:
        tasks = [benchmark_host(session, host, count) for host in hosts]
        results = await asyncio.gather(*tasks)
        return results


def format_output(stats: List[Dict]) -> str:
    """Форматирует статистику для вывода."""
    output = []
    for stat in stats:
        output.append("-" * 30)
        output.append(f"Host: {stat['Host']}")
        output.append(f"Success: {stat['Success']}")
        output.append(f"Failed: {stat['Failed']}")
        output.append(f"Errors: {stat['Errors']}")
        output.append(f"Min: {stat['Min']:.4f} s")
        output.append(f"Max: {stat['Max']:.4f} s")
        output.append(f"Avg: {stat['Avg']:.4f} s")
    output.append("-" * 30)
    return "\n".join(output)


def main():
    parser = argparse.ArgumentParser(description="Утилита для тестирования доступности серверов.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-H", "--hosts", type=str, help="Список хостов через запятую (например, https://ya.ru,https://google.com)")
    group.add_argument("-F", "--file", type=str, help="Путь к файлу со списком хостов (каждый хост на новой строке)")

    parser.add_argument("-C", "--count", type=int, default=1, help="Количество запросов на каждый хост (по умолчанию 1)")
    parser.add_argument("-O", "--output", type=str, help="Путь к файлу для сохранения вывода")

    args = parser.parse_args()

    if args.count <= 0:
        print("Ошибка: Количество запросов (-C/--count) должно быть больше нуля.", file=sys.stderr)
        sys.exit(1)

    hosts_list = []

    if args.hosts:
        hosts_list = args.hosts.split(",")
    elif args.file:
        try:
            with open(args.file, "r", encoding="utf-8") as f:
                hosts_list = [line.strip() for line in f if line.strip()]
        except FileNotFoundError:
            print(f"Ошибка: Файл '{args.file}' не найден.", file=sys.stderr)
            sys.exit(1)
        except Exception as e:
            print(f"Ошибка при чтении файла '{args.file}': {e}", file=sys.stderr)
            sys.exit(1)

    valid_hosts = []
    for host in hosts_list:
        if validate_url(host):
            valid_hosts.append(host)
        else:
            print(f"Предупреждение: Некорректный формат URL '{host}'. Пропускаем.", file=sys.stderr)

    if not valid_hosts:
        print("Ошибка: Не найдено корректных URL для тестирования.", file=sys.stderr)
        sys.exit(1)

    try:
        if sys.platform == 'win32':
             asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        results = asyncio.run(run_benchmark(valid_hosts, args.count))
    except KeyboardInterrupt:
        print("\nПрограмма прервана пользователем.", file=sys.stderr)
        sys.exit(0)
    except Exception as e:
        print(f"\nПроизошла критическая ошибка: {e}", file=sys.stderr)
        sys.exit(1)

    formatted_output = format_output(results)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(formatted_output)
            print(f"Результаты успешно сохранены в файл '{args.output}'")
        except IOError as e:
            print(f"Ошибка при сохранении в файл '{args.output}': {e}", file=sys.stderr)
            print(formatted_output)
    else:
        print(formatted_output)


if __name__ == "__main__":
    main()
