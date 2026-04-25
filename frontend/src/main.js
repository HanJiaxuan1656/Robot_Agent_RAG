import { createApp } from "vue";
import ElementPlus from "element-plus";
import {
  ArrowDown,
  ArrowRight,
  Connection,
  Delete,
  Plus,
  Promotion,
  SwitchButton,
} from "@element-plus/icons-vue";
import "element-plus/dist/index.css";
import "./styles.css";
import App from "./App.vue";

const app = createApp(App);

app.use(ElementPlus);

app.component("ArrowDown", ArrowDown);
app.component("ArrowRight", ArrowRight);
app.component("Connection", Connection);
app.component("Delete", Delete);
app.component("Plus", Plus);
app.component("Promotion", Promotion);
app.component("SwitchButton", SwitchButton);

app.mount("#app");
