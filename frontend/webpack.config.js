const path = require("path");
const fs = require("fs");
const MiniCssExtractPlugin = require("mini-css-extract-plugin");
const TerserPlugin = require("terser-webpack-plugin");
const { EsbuildPlugin } = require("esbuild-loader");

const outputDir = path.resolve(__dirname, "../core/posts/static/posts");

module.exports = {
  entry: {
    site: "./src/scss/site.scss",
    main: "./src/scss/main.scss",
    detail: "./src/scss/detail.scss",
    add: "./src/scss/add.scss",
    categories: "./src/scss/categories.scss",
    index: "./src/scss/index.scss",
    list: "./src/scss/list.scss",
    form: "./src/scss/form.scss",
    gallery: "./src/scss/gallery.scss",
    planner: "./src/scss/planner.scss",
    atlas: "./src/scss/atlas.scss",
    "j-atlas": "./src/js/atlas.js",
    "j-planner": "./src/js/planner.js",
    "design-system": "./src/scss/design-system.scss",
    "j-design-system": "./src/js/design-system.js",
    "j-design-system-audit": "./src/js/design-system-audit.js",
    "nginx-analytics": "./src/scss/nginx-analytics.scss",
    "j-reading-navigation": "./src/js/reading-navigation.js",
    "j-market": "./src/js/market.js",
    "j-potato-sections": "./src/js/potato-sections.js",
    "j-index": "./src/js/index.js",
    "j-detail": "./src/js/detail.js",
    "j-gallery": "./src/js/gallery.js",
    "j-profile": "./src/js/profile.js"
  },
  context: __dirname,
  target: ["web", "es2017"],
  output: {
    path: outputDir,
    filename: "[name].js",
    clean: false
  },
  optimization: {
    minimize: true,
    minimizer: [
      new TerserPlugin({
        extractComments: false,
        terserOptions: {
          format: { comments: false },
          toplevel: true
        }
      }),
      new EsbuildPlugin({ include: /\.css$/, css: true, target: "es2017" })
    ]
  },
  module: {
    rules: [
      {
        test: /\.scss$/,
        use: [
          MiniCssExtractPlugin.loader,
          "css-loader",
          {
            loader: "sass-loader",
            options: {
              implementation: require("sass"),
              sassOptions: {
                quietDeps: true,
                charset: false
              }
            }
          }
        ]
      },
      {
        test: /\.css$/,
        use: [
          MiniCssExtractPlugin.loader,
          {
            loader: "css-loader",
            options: { url: false }
          }
        ]
      },
      {
        test: /\.(woff(2)?|ttf|eot|svg)(\?v=\d+\.\d+\.\d+)?$/,
        type: "asset/resource"
      }
    ]
  },
  plugins: [
    {
      apply(compiler) {
        compiler.hooks.thisCompilation.tap("CopyHtmxPlugin", (compilation) => {
          compilation.emitAsset(
            "htmx.min.js",
            new compiler.webpack.sources.RawSource(
              fs.readFileSync(require.resolve("htmx.org/dist/htmx.min.js"))
            )
          );
        });
      }
    },
    new MiniCssExtractPlugin({
      filename: "[name].css",
      chunkFilename: "[id].css"
    })
  ]
};
