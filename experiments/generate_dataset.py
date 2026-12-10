
import csv
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).parent
FRAMES_DIR = ROOT / "dataset" / "frames"
CSV_PATH = ROOT / "dataset" / "ground_truth.csv"

WIDTH, HEIGHT = 640, 360
TOTAL_FRAMES = 120
SLIDE_INTERVAL = 20



def create_slide(slide_number):
    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(image)

    # Different visual themes for each slide
    themes = [
        ("#203864", "#D9EAF7"),
        ("#145A32", "#D5F5E3"),
        ("#7D3C98", "#E8DAEF"),
        ("#922B21", "#FADBD8"),
        ("#B9770E", "#FCF3CF"),
    ]

    header_color, content_color = themes[(slide_number - 1) % len(themes)]

    # Header
    draw.rectangle(
        (0, 0, WIDTH, 75),
        fill=header_color
    )

    draw.text(
        (25, 25),
        f"LECTURE PRESENTATION - SLIDE {slide_number}",
        fill="white"
    )

    # Main content
    draw.rectangle(
        (35, 105, 605, 325),
        fill=content_color
    )

    draw.text(
        (55, 125),
        f"TOPIC {slide_number}",
        fill="black"
    )

    # Different layouts for different slides
    if slide_number == 1:
        draw.rectangle((55, 175, 280, 280), fill="#3498DB")
        draw.ellipse((350, 175, 500, 290), fill="#E67E22")

    elif slide_number == 2:
        draw.ellipse((70, 165, 230, 300), fill="#2ECC71")
        draw.rectangle((300, 165, 540, 270), fill="#1ABC9C")

    elif slide_number == 3:
        draw.polygon(
            [(100, 170), (250, 290), (400, 170)],
            fill="#9B59B6"
        )
        draw.rectangle((420, 175, 550, 290), fill="#34495E")

    elif slide_number == 4:
        draw.rectangle((65, 165, 250, 290), fill="#E74C3C")
        draw.ellipse((350, 165, 530, 290), fill="#F1C40F")

    else:
        draw.rectangle((60, 160, 180, 290), fill="#16A085")
        draw.rectangle((220, 160, 340, 290), fill="#2980B9")
        draw.rectangle((380, 160, 500, 290), fill="#8E44AD")

    draw.text(
        (40, 335),
        "Educational content and diagrams",
        fill="black"
    )

    return image



def generate_frame(slide_number, frame_number, scenario):
    image = create_slide(slide_number)
    draw = ImageDraw.Draw(image)

    if scenario == "cursor":
        x = 80 + (frame_number % 15) * 25
        y = 250 + (frame_number % 5) * 8
        draw.ellipse((x, y, x + 12, y + 12), fill="red")

    elif scenario == "animation":
        x = 80 + (frame_number % 10) * 35
        draw.rectangle((x, 245, x + 35, 275), fill="orange")

    elif scenario == "embedded_video":
        x1, y1, x2, y2 = 390, 100, 590, 260
        colors = ["red", "blue", "green", "yellow", "purple"]
        color = colors[frame_number % len(colors)]
        draw.rectangle((x1, y1, x2, y2), fill=color)
        draw.text((420, 170), "VIDEO", fill="white")

    return image


def main():
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)

    scenarios = ["normal", "cursor", "animation", "embedded_video"]
    rows = []
    frame_number = 0

    for scenario in scenarios:
        previous_slide = None

        for i in range(TOTAL_FRAMES // len(scenarios)):
            if scenario == "normal":
                slide_number = (i // 5) + 1
            else:
                slide_number = 1

            true_change = int(
            scenario == "normal"
            and previous_slide is not None
            and slide_number != previous_slide
            )

            image = generate_frame(
                slide_number, i, scenario
            )

            filename = f"frame_{frame_number:04d}.png"
            image.save(FRAMES_DIR / filename)

            rows.append({
                "frame": frame_number,
                "image_path": f"frames/{filename}",
                "scenario": scenario,
                "true_change": true_change
            })

            previous_slide = slide_number
            frame_number += 1

    with open(CSV_PATH, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "frame", "image_path", "scenario", "true_change"
            ]
        )
        writer.writeheader()
        writer.writerows(rows)

    print("Dataset generated successfully!")
    print("Frames:", frame_number)
    print("Ground truth:", CSV_PATH)


if __name__ == "__main__":
    main()
