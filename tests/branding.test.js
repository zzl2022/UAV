import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const read = path => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
const SYSTEM = '无人机目标侦测红蓝攻防仿真推演系统';
const MODULES = ['蓝方态势构建', '红方装备建模', '攻防仿真推演'];
const OLD_MODULES = /三维环境建模|感知装备建模|部署仿真推演/;

test('主界面标题与三个模块入口使用新名称', () => {
  const main = read('src/main.js');
  assert.ok(main.includes(`<h1>${SYSTEM}</h1>`));
  for (const label of MODULES) {
    assert.ok(main.includes(`</span>${label}<i class="ac8-launcher-bracket`), label);
  }
  assert.doesNotMatch(main, OLD_MODULES);
  assert.ok(read('index.html').includes(`<title>${SYSTEM}</title>`));
});

test('登录页使用新系统名和模块名', () => {
  const login = read('public/login.html');
  assert.ok(login.includes(`<title>登录 · ${SYSTEM}</title>`));
  assert.ok(login.includes('无人机目标侦测<br>红蓝攻防仿真推演系统'));
  assert.ok(login.includes(MODULES.join(' · ')));
  assert.doesNotMatch(login, OLD_MODULES);
});

test('项目问答与导出报告使用新系统名和模块名', () => {
  const guide = read('backend/project_chat.py');
  assert.ok(guide.includes('蓝方态势构建 → 场景模型'));
  assert.ok(guide.includes('红方装备建模可查看'));
  assert.ok(guide.includes('攻防仿真推演 → 推演输入 → 方案生成'));
  assert.doesNotMatch(guide, OLD_MODULES);
  assert.ok(read('src/task3/deployment-pdf.js').includes(`'${SYSTEM}'`));
  assert.ok(read('src/task3/device-explanation-pdf.js').includes(SYSTEM));
  assert.ok(read('backend/plan_export/figures.py').includes(`${SYSTEM} · 自动生成图件`));
});
