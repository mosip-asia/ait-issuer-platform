# ==============================================================================
# Custom Branded Inji Verify UI
# ==============================================================================
# Extends upstream injistack/inji-verify-ui:0.17.0 with custom AIT branding:
# - Replaces default Inji logo with AIT Verify SVG logo
# - Injects custom AIT theme stylesheet (custom teal brand colors)
# - Recolours upstream's hardcoded orange-to-purple gradient to teal
# ==============================================================================
FROM injistack/inji-verify-ui:0.17.0

# Copy custom AIT branding logo and assets
COPY src/verifier/assets/inji_verify.svg /usr/share/nginx/html/assets/images/inji_verify.svg

# Inject custom theme stylesheet into index.html
COPY src/verifier/theme.css /usr/share/nginx/html/theme.css
RUN sed -i 's|</head>|<link rel="stylesheet" href="/theme.css"></head>|' /usr/share/nginx/html/index.html

# Upstream hardcodes its orange-to-purple gradient stops in its SVG files (scan frame, icons) and in the inline SVGs
# of its JS bundle, outside any theme setting. Map each stop to a teal ramp, darkest first, like upstream's order.
RUN cd /usr/share/nginx/html && sed -i \
      -e 's/#FF5300/#115e59/gI' -e 's/#FB5103/#10645e/gI' -e 's/#F04C0F/#0f6b64/gI' -e 's/#DE4322/#0f716a/gI' \
      -e 's/#C5363C/#0f766e/gI' -e 's/#A4265F/#0e7f76/gI' -e 's/#7C1389/#0e897f/gI' -e 's/#5B03AD/#0d9488/gI' \
      -e 's/#FF7F00/#0f766e/gI' \
      static/media/*.svg static/js/main.*.js
