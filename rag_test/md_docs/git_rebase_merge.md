# Git：merge 与 rebase 的差异

## 两种整合分支的方式
当你需要把 feature 分支与 main 的最新改动合并时，有两条路径：
- **merge**：产生一个新的**合并提交（merge commit）**，它有两条父链，保留分支真实
  的拓扑历史。历史图形化后呈"菱形"，非快进（non-fast-forward）。
- **rebase**：把 feature 分支上的提交"摘下来"，在目标分支顶端**依次重放**，生成
  一批哈希不同的新提交，得到一条线性历史。

## 提交历史与可读性
- rebase 后历史是一条直线，`git log` 更清爽、便于 bisect 与代码审查。
- merge 保留了分支并行开发的痕迹，能真实反映"何时从哪分叉、何时合回"。
- 变基会**重写提交历史**（commit 的 parent 和时间都变化，SHA 改变），这是它与
  merge 最本质的区别。

## 变基的黄金法则
**绝不要对已推送到公共/共享分支的提交执行 rebase。** 因为 rebase 会改写提交哈希，
一旦别人已基于这些提交工作，强推（`--force-with-lease`）会导致协作者历史冲突、
重复提交。只对本地尚未共享的提交变基才是安全的。

## 冲突处理
- merge 冲突通常一次性解决；rebase 冲突会逐个提交地弹出，需要在每次重放停住时
  解决，然后 `git rebase --continue`，也可 `--skip` 跳过或 `--abort` 放弃回到原状。
- `git rerere`（reuse recorded resolution）可记住冲突解决方案，在重复变基时自动复用。

## 相关命令速记
- `git rebase main`：把当前分支变基到 main。
- `git rebase -i HEAD~3`：交互式变基，可 squash 合并、reword、重排、删除提交。
- `git merge --no-ff feature`：即使能快进也强制生成合并提交，保留分支信息。
