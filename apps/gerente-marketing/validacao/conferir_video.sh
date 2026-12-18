#!/bin/zsh
# Conferência objetiva de um vídeo gerado: formato, duração, barras pretas, som e folha de quadros.
# Uso: conferir_video.sh <arquivo.mp4> <pasta-de-saida>
set -u
V="$1"; OUT="$2"; mkdir -p "$OUT"
echo "== arquivo"; ls -la "$V"; shasum -a 256 "$V" | cut -c1-64
echo "== formato"
ffprobe -v error -show_entries format=duration,size,bit_rate:stream=index,codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels,duration -of default=nw=1 "$V"
echo "== barras pretas (cropdetect: se w:h for menor que o quadro, tem barra)"
ffmpeg -hide_banner -nostats -i "$V" -vf "cropdetect=24:2:0" -an -f null - 2>&1 | grep -o 'crop=[0-9:]*' | sort | uniq -c | sort -rn | head -3
echo "== quadros pretos ou congelados"
ffmpeg -hide_banner -nostats -i "$V" -vf "blackdetect=d=0.2:pix_th=0.10,freezedetect=n=0.003:d=0.8" -an -f null - 2>&1 | grep -E 'black_start|freeze_start|freeze_end' | head -10
echo "== cortes de cena"
ffmpeg -hide_banner -nostats -i "$V" -vf "select='gt(scene,0.30)',showinfo" -an -f null - 2>&1 | grep -o 'pts_time:[0-9.]*' | head -10
echo "== som"
ffmpeg -hide_banner -nostats -i "$V" -vn -af "volumedetect" -f null - 2>&1 | grep -E 'mean_volume|max_volume' || echo "SEM FAIXA DE SOM"
ffmpeg -hide_banner -nostats -i "$V" -vn -af "silencedetect=n=-38dB:d=0.6" -f null - 2>&1 | grep -E 'silence_(start|end)' | head -12
echo "== folha de quadros (1 por segundo) e forma de onda"
ffmpeg -loglevel error -y -i "$V" -vf "fps=1,scale=270:-2,tile=8x2:padding=6:margin=6" -frames:v 1 "$OUT/folha.jpg"
ffmpeg -loglevel error -y -i "$V" -filter_complex "showwavespic=s=1200x200:colors=white" -frames:v 1 "$OUT/onda.png" 2>/dev/null
ffmpeg -loglevel error -y -i "$V" -vf "fps=2,scale=540:-2" "$OUT/q_%03d.jpg"
ls "$OUT" | head -50
