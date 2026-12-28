import { createApp } from 'vue';
import { ActionSheet, Button, Cell, CellGroup, Checkbox, Divider, Empty, Field, List, NavBar, NoticeBar, Radio, RadioGroup, Search, Step, Steps, Switch, Tab, Tabs, Tag } from 'vant';
import 'vant/lib/index.css';
import './style.css';
import App from './App.vue';

const app = createApp(App);
[ActionSheet, Button, Cell, CellGroup, Checkbox, Divider, Empty, Field, List, NavBar, NoticeBar, Radio, RadioGroup, Search, Step, Steps, Switch, Tab, Tabs, Tag].forEach((component) => app.use(component));
app.mount('#app');
